import { describe, expect, it, vi } from "vitest";

import { nextScanAttempt, shouldSendScan } from "./scanAttempt";

describe("nextScanAttempt", () => {
  it("mints a new id for a first presentation", () => {
    vi.stubGlobal("crypto", { randomUUID: () => "id-1" });

    expect(nextScanAttempt(null, "4620000000012")).toEqual({
      barcode: "4620000000012",
      clientUuid: "id-1",
    });
  });

  it("reuses the id when the same barcode is presented again", () => {
    const inFlight = { barcode: "4620000000012", clientUuid: "id-1" };

    expect(nextScanAttempt(inFlight, "4620000000012")).toBe(inFlight);
  });

  it("mints a new id when a different barcode arrives", () => {
    vi.stubGlobal("crypto", { randomUUID: () => "id-2" });
    const inFlight = { barcode: "4620000000012", clientUuid: "id-1" };

    expect(nextScanAttempt(inFlight, "4620000000099")).toEqual({
      barcode: "4620000000099",
      clientUuid: "id-2",
    });
  });
});

describe("shouldSendScan", () => {
  it("sends only when the camera is free, the sheet is open, and the server is reachable", () => {
    expect(shouldSendScan({ busy: false, locked: false, online: true })).toBe(true);
  });

  it("drops a read while a scan is already in the air", () => {
    expect(shouldSendScan({ busy: true, locked: false, online: true })).toBe(false);
  });

  it("drops a read after the position has finished", () => {
    expect(shouldSendScan({ busy: false, locked: true, online: true })).toBe(false);
  });

  it("does not mutate while offline", () => {
    expect(shouldSendScan({ busy: false, locked: false, online: false })).toBe(false);
  });
});
