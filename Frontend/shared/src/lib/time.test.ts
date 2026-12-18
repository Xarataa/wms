/**
 * Time. Doc 02 section 5.2, BR-50.
 *
 * The cases that matter are the ones where UTC and Tbilisi disagree about the
 * date. Georgia is UTC+4 all year, so anything after 20:00 UTC is already the
 * next day in the warehouse - and that is exactly the window a distributor's
 * evening orders arrive in.
 */

import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatDateTime,
  formatDuration,
  formatTime,
  isToday,
  minutesSince,
  NO_TIME,
  parseInstant,
  warehouseDay,
  WAREHOUSE_TIME_ZONE,
} from "./time";

const LABELS = { minute: "min", hour: "h" };

describe("the zone", () => {
  it("is named, not inherited from the device", () => {
    expect(WAREHOUSE_TIME_ZONE).toBe("Asia/Tbilisi");
  });

  it("shifts a UTC instant forward by four hours", () => {
    // 09:14 UTC is 13:14 in the warehouse. A test that ran with the machine set
    // to Tbilisi would pass either way, which is why this asserts the shifted
    // value rather than round-tripping.
    expect(formatTime("2026-08-18T09:14:22.000Z")).toBe("13:14");
  });
});

describe("formatTime", () => {
  it("uses a twenty-four hour clock", () => {
    // A shift crosses noon, so "07:21" and "19:21" must not read the same.
    expect(formatTime("2026-08-18T03:21:00.000Z")).toBe("07:21");
    expect(formatTime("2026-08-18T15:21:00.000Z")).toBe("19:21");
  });

  it("pads to two digits", () => {
    expect(formatTime("2026-08-18T01:05:00.000Z")).toBe("05:05");
  });

  it("renders midnight as 00:00, never 24:00", () => {
    // 20:00 UTC is midnight in Tbilisi. Some formatters emit "24:00" for this.
    expect(formatTime("2026-08-17T20:00:00.000Z")).toBe("00:00");
  });
});

describe("formatDate", () => {
  it("writes the day first, with dots", () => {
    expect(formatDate("2026-08-18T09:14:22.000Z")).toBe("18.08.2026");
  });

  it("rolls to the next day for a late-evening UTC instant", () => {
    // 21:30 UTC on the 17th is 01:30 on the 18th in the warehouse.
    expect(formatDate("2026-08-17T21:30:00.000Z")).toBe("18.08.2026");
  });

  it("combines into a date and time", () => {
    expect(formatDateTime("2026-08-18T09:14:22.000Z")).toBe("18.08.2026 13:14");
  });
});

describe("warehouseDay — BR-50", () => {
  it("is the Tbilisi calendar day, not the UTC one", () => {
    // The bug this exists to prevent: `iso.slice(0, 10)` gives "2026-08-17"
    // here, filing an order under the previous day's work.
    expect(warehouseDay("2026-08-17T22:30:00.000Z")).toBe("2026-08-18");
    expect("2026-08-17T22:30:00.000Z".slice(0, 10)).toBe("2026-08-17");
  });

  it("agrees with UTC during the working day", () => {
    expect(warehouseDay("2026-08-18T09:14:22.000Z")).toBe("2026-08-18");
  });

  it("crosses a month boundary correctly", () => {
    expect(warehouseDay("2026-08-31T21:00:00.000Z")).toBe("2026-09-01");
  });

  it("crosses a year boundary correctly", () => {
    expect(warehouseDay("2026-12-31T20:00:00.000Z")).toBe("2027-01-01");
  });

  it("groups two orders from the same warehouse evening under one key", () => {
    // BR-10 and BR-11 group a distributor's orders by business day. These two
    // arrive either side of UTC midnight and must not split into two groups.
    const first = warehouseDay("2026-08-18T21:00:00.000Z");
    const second = warehouseDay("2026-08-18T23:45:00.000Z");
    expect(first).toBe(second);
    expect(first).toBe("2026-08-19");
  });
});

describe("isToday", () => {
  it("compares Tbilisi days, not UTC days", () => {
    const now = new Date("2026-08-18T02:00:00.000Z"); // 06:00 in the warehouse
    expect(isToday("2026-08-17T21:00:00.000Z", now)).toBe(true); // 01:00 the 18th
    expect(isToday("2026-08-17T19:00:00.000Z", now)).toBe(false); // 23:00 the 17th
  });
});

describe("minutesSince", () => {
  const now = new Date("2026-08-18T09:00:00.000Z");

  it("counts whole minutes", () => {
    expect(minutesSince("2026-08-18T08:53:00.000Z", now)).toBe(7);
  });

  it("floors a partial minute rather than rounding up", () => {
    expect(minutesSince("2026-08-18T08:59:01.000Z", now)).toBe(0);
  });

  it("never returns a negative for a clock that runs fast", () => {
    // A phone a few seconds ahead would otherwise put "-1 min" on the manager's
    // dashboard, which reads as a broken app rather than a wrong clock.
    expect(minutesSince("2026-08-18T09:05:00.000Z", now)).toBe(0);
  });
});

describe("formatDuration — doc 05 section 3.3", () => {
  const now = new Date("2026-08-18T09:00:00.000Z");

  it("shows minutes below an hour", () => {
    expect(formatDuration("2026-08-18T08:53:00.000Z", LABELS, now)).toBe("7 min");
  });

  it("stays readable once a position has been stuck for hours", () => {
    expect(formatDuration("2026-08-18T07:55:00.000Z", LABELS, now)).toBe("1 h 05 min");
    expect(formatDuration("2026-08-18T03:00:00.000Z", LABELS, now)).toBe("6 h 00 min");
  });

  it("crosses the fifteen-minute amber threshold in the right place", () => {
    // Doc 05 section 3.3: over fifteen minutes highlights amber. The value the
    // dashboard tests against has to be exact at the boundary.
    expect(minutesSince("2026-08-18T08:45:00.000Z", now)).toBe(15);
    expect(minutesSince("2026-08-18T08:44:59.000Z", now)).toBe(15);
    expect(minutesSince("2026-08-18T08:44:00.000Z", now)).toBe(16);
  });
});

describe("missing and malformed timestamps", () => {
  it("renders an absent timestamp as a dash", () => {
    // An order that was never completed, a shift still open.
    expect(formatTime(null)).toBe(NO_TIME);
    expect(formatDate(undefined)).toBe(NO_TIME);
    expect(formatDateTime(null)).toBe(NO_TIME);
    expect(formatDuration(null, LABELS)).toBe(NO_TIME);
  });

  it("returns null for an absent day rather than a string", () => {
    expect(warehouseDay(null)).toBeNull();
    expect(minutesSince(null)).toBeNull();
  });

  it("refuses to render the words 'Invalid Date' to a picker", () => {
    // `new Date("nonsense").toLocaleString()` returns the literal string
    // "Invalid Date", which reaches the screen looking like a deliberate label.
    expect(parseInstant("nonsense")).toBeNull();
    expect(formatDateTime("nonsense")).toBe(NO_TIME);
    expect(formatDateTime("")).toBe(NO_TIME);
  });
});
