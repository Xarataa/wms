/**
 * Domain errors. Doc 05 §1, doc 02 §5.4.
 *
 * The test that earns this file is the exhaustiveness one. Doc 05 says a
 * generic "something went wrong" is a bug, and the way that bug actually
 * arrives is not carelessness — it is somebody adding an error code to
 * `ERROR_CATALOG` in Django, months from now, with no reason to think about
 * what a picker sees when it fires.
 */

import { describe, expect, it } from "vitest";

import CATALOG from "../types/error-codes.json";
import { ApiError, ERROR_PRESENTATION, isApiErrorBody, isKnownErrorCode } from "./errors";

const envelope = (code: string, details?: Record<string, unknown>) => ({
  error: {
    code,
    message: "This position is being collected by Marco Rossi.",
    messageKa: "ამ პოზიციას აგროვებს Marco Rossi.",
    ...(details ? { details } : {}),
  },
});

describe("every code the server can send has a designed state", () => {
  it("covers the whole backend catalog", () => {
    const fromBackend = Object.keys(CATALOG).sort();
    const designed = Object.keys(ERROR_PRESENTATION).sort();

    expect(designed).toEqual(fromBackend);
  });

  it("designs nothing the backend cannot send", () => {
    // A presentation for a code that no longer exists is dead weight that reads
    // as coverage.
    const orphans = Object.keys(ERROR_PRESENTATION).filter((code) => !(code in CATALOG));

    expect(orphans).toEqual([]);
  });

  it("gives every state a note saying why it is that state", () => {
    const silent = Object.entries(ERROR_PRESENTATION)
      .filter(([, presentation]) => presentation.note.trim().length < 20)
      .map(([code]) => code);

    expect(silent).toEqual([]);
  });

  it("has at least one error code, so an empty catalog cannot pass", () => {
    // Without this, a broken export producing `{}` would make the two
    // assertions above trivially true.
    expect(Object.keys(CATALOG).length).toBeGreaterThan(30);
  });
});

describe("presentation choices that matter", () => {
  it("never offers a retry for a rule that will refuse again", () => {
    // Retrying a claim on a position somebody else holds fails identically. A
    // retry button that never works teaches people to distrust every other one.
    for (const code of [
      "POSITION_ALREADY_HELD",
      "PICKER_ALREADY_HOLDING",
      "WRONG_PRODUCT",
      "OVER_QUANTITY",
      "HOLDING_POSITION",
      "ALREADY_WRITTEN_OFF",
    ] as const) {
      expect(ERROR_PRESENTATION[code].retryable).toBe(false);
    }
  });

  it("offers a retry when the system failed rather than the person", () => {
    expect(ERROR_PRESENTATION.ONEC_UNAVAILABLE.retryable).toBe(true);
    expect(ERROR_PRESENTATION.INTERNAL_ERROR.retryable).toBe(true);
    expect(ERROR_PRESENTATION.RATE_LIMITED.retryable).toBe(true);
  });

  it("takes over the screen only for the three scan rejections", () => {
    // BR-84 makes the flash the picker's primary feedback channel. Anything
    // else stealing the whole screen mid-pick would compete with it.
    const fullScreen = Object.entries(ERROR_PRESENTATION)
      .filter(([, presentation]) => presentation.tone === "scan")
      .map(([code]) => code)
      .sort();

    expect(fullScreen).toEqual(["OVER_QUANTITY", "UNKNOWN_BARCODE", "WRONG_PRODUCT"]);
  });

  it("sends a signed-out person to the login screen", () => {
    // BR-54: signing in elsewhere signs this device out. BR-86: deactivation
    // takes effect on the next request, possibly mid-shift.
    expect(ERROR_PRESENTATION.NOT_AUTHENTICATED.redirectTo).toBe("/login");
    expect(ERROR_PRESENTATION.ACCOUNT_DEACTIVATED.redirectTo).toBe("/login");
  });

  it("sends an ungated picker to clock-in rather than explaining BR-70", () => {
    expect(ERROR_PRESENTATION.NOT_CLOCKED_IN.tone).toBe("redirect");
    expect(ERROR_PRESENTATION.NOT_CLOCKED_IN.redirectTo).toBe("/clock-in");
  });

  it("points BR-04 at the position that is blocking clock-out", () => {
    // Doc 05 §2.11: a direct link to that position rather than a dead end.
    expect(ERROR_PRESENTATION.HOLDING_POSITION.redirectTo).toBe("held-position");
    expect(ERROR_PRESENTATION.PICKER_ALREADY_HOLDING.redirectTo).toBe("held-position");
  });
});

describe("ApiError", () => {
  it("carries the code, both languages, and the details", () => {
    const error = new ApiError(envelope("OVER_QUANTITY", { excess: 8 }), 409);

    expect(error.code).toBe("OVER_QUANTITY");
    expect(error.status).toBe(409);
    expect(error.details.excess).toBe(8);
  });

  it("returns the message in the language being shown", () => {
    const error = new ApiError(envelope("POSITION_ALREADY_HELD"), 409);

    expect(error.text("en")).toContain("Marco Rossi");
    expect(error.text("ka")).toContain("აგროვებს");
  });

  it("takes the interpolated text from the server, never from a local table", () => {
    // Only the server knows the holder's name, so the frontend has no template
    // to fill. This asserts the value came off the wire.
    const error = new ApiError(envelope("POSITION_ALREADY_HELD"), 409);

    expect(error.text("ka")).not.toContain("{holderName}");
    expect(error.text("en")).not.toContain("{holderName}");
  });

  it("is a real Error, so it survives a throw and a stack trace", () => {
    const error = new ApiError(envelope("NOT_FOUND"), 404);

    expect(error).toBeInstanceOf(Error);
    expect(error.name).toBe("ApiError");
    expect(() => {
      throw error;
    }).toThrow(ApiError);
  });

  it("degrades a code it does not know to a readable banner", () => {
    // A frontend older than the backend it talks to must still show something a
    // person can read. The server's message is already in both languages.
    const error = new ApiError(envelope("SOMETHING_ADDED_LATER"), 409);

    expect(isKnownErrorCode(error.code)).toBe(false);
    expect(error.presentation().tone).toBe("banner");
    expect(error.presentation().retryable).toBe(true);
    expect(error.text("ka")).toContain("აგროვებს");
  });

  it("treats missing details as empty rather than undefined", () => {
    // So a caller can read `error.details.excess` without guarding first.
    expect(new ApiError(envelope("NOT_FOUND"), 404).details).toEqual({});
  });
});

describe("recognising the envelope", () => {
  it("accepts what the server actually sends", () => {
    expect(isApiErrorBody(envelope("NOT_FOUND"))).toBe(true);
  });

  it("rejects anything else, including near misses", () => {
    expect(isApiErrorBody(null)).toBe(false);
    expect(isApiErrorBody(undefined)).toBe(false);
    expect(isApiErrorBody("NOT_FOUND")).toBe(false);
    expect(isApiErrorBody({ detail: "Not found." })).toBe(false); // raw DRF shape
    expect(isApiErrorBody({ error: "NOT_FOUND" })).toBe(false);
    expect(isApiErrorBody({ error: {} })).toBe(false);
  });
});
