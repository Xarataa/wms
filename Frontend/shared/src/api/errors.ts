/**
 * Domain errors, and what each one looks like on screen. Doc 05 §1, doc 02 §5.4.
 *
 * The rule: *every domain error code maps to a designed state — a generic
 * "something went wrong" is a bug.*
 *
 * **The text is not this module's job.** The server sends both languages,
 * already interpolated, because only the server knows the holder's name, the
 * excess quantity, or how many units go back on the shelf. This module decides
 * the *presentation*: how loud it is, whether the picker can carry on, and what
 * the recovery action is.
 *
 * The catalog is exported from Django by `manage.py export_error_codes` and
 * committed. `errors.test.ts` asserts this map covers every code in it, so a
 * thirty-ninth error code added on the backend fails a build here rather than
 * arriving in an aisle as an untranslated string on a grey background.
 */

import CATALOG from "../types/error-codes.json";

/** Every code the server can send. Derived from the catalog, so it cannot drift. */
export type ErrorCode = keyof typeof CATALOG;

/** Doc 02 §5.3, doc 04 §8. One envelope for every failure. */
export interface ApiErrorBody {
  readonly error: {
    readonly code: string;
    readonly message: string;
    readonly messageKa: string;
    readonly details?: Record<string, unknown>;
  };
}

/**
 * How loudly to say it.
 *
 * `scan` is its own severity because BR-84 makes it the picker's primary
 * feedback channel: a full-screen flash of at least 400 ms, red or green, with
 * an icon and text so it never depends on colour alone. Nothing else in either
 * app takes over the screen.
 */
export type ErrorTone =
  /** Full-screen red flash, camera keeps running. The picker scans the right thing next. */
  | "scan"
  /** A blocking dialog. The action did not happen and needs a decision. */
  | "modal"
  /** An inline message beside the control that caused it. */
  | "inline"
  /** A banner across the top. Something is wrong with the system, not this action. */
  | "banner"
  /** Sends the person somewhere else — signed out, or to the position they hold. */
  | "redirect";

export interface ErrorPresentation {
  readonly tone: ErrorTone;
  /**
   * Whether the person can simply try the same thing again and it might work.
   * False for every rule violation: retrying a claim on a held position just
   * fails again, and a retry button that never works erodes trust in every
   * other one.
   */
  readonly retryable: boolean;
  /** Where the person should end up, when the answer is "not here". */
  readonly redirectTo?: "/login" | "/clock-in" | "held-position";
  /** Why this presentation, in one line. Read by whoever changes it next. */
  readonly note: string;
}

/**
 * Every code, deliberately spelled out rather than defaulted.
 *
 * A `Record<ErrorCode, ...>` and no fallback: TypeScript refuses to compile a
 * missing key, so a new backend code breaks the build at the type level as well
 * as in the test. Both, because the type check only fires if somebody runs
 * `types:generate` first.
 */
export const ERROR_PRESENTATION: Record<ErrorCode, ErrorPresentation> = {
  // --- scanning: the picker is mid-task and the camera stays live ----------
  WRONG_PRODUCT: {
    tone: "scan",
    retryable: false,
    note: "BR-03. Red flash; the picker scans the right bottle next, dismissing nothing.",
  },
  OVER_QUANTITY: {
    tone: "scan",
    retryable: false,
    note: "BR-40. The server names the excess in `details.excess`; the flash must show it.",
  },
  QTY_IS_ZERO: {
    tone: "inline",
    retryable: false,
    note:
      "BR-15 against BR-18. Zero found is a not-found, and the two go to " +
      "different manager queues. Inline beside the stepper, next to the note " +
      "the screen already shows at zero — the tab to use is two centimetres " +
      "above the picker's thumb, so this is the guarantee rather than the " +
      "everyday path.",
  },
  QTY_NOT_SHORT: {
    tone: "inline",
    retryable: false,
    note:
      "BR-18. A shortage is fewer than the order needs. Inline beside the stepper, " +
      "because the fix is to change the number — or to scan the units after all. " +
      "The control clamps to one below the required quantity, so a picker should " +
      "not be able to reach this; it is the guarantee, not the everyday path.",
  },
  UNKNOWN_BARCODE: {
    tone: "scan",
    retryable: false,
    note: "BR-37. Not in the catalog. A manager has to import it; the picker cannot fix this.",
  },

  // --- the picking rules: refusals that need explaining, not retrying ------
  POSITION_ALREADY_HELD: {
    tone: "modal",
    retryable: false,
    note: "BR-01. Names the holder, so it reads as a colleague rather than a fault.",
  },
  PICKER_ALREADY_HOLDING: {
    tone: "redirect",
    redirectTo: "held-position",
    retryable: false,
    note: "BR-02. The lock banner already explains why; take them to the position it names.",
  },
  NOT_HOLDER: {
    tone: "modal",
    retryable: false,
    note: "BR-01. Usually a force-release that happened while the screen was open.",
  },
  WRONG_DEPARTMENT: {
    tone: "modal",
    retryable: false,
    note: "BR-12. Should be unreachable — All Items renders no claim button (BR-55).",
  },
  ORDER_ASSIGNED_TO_OTHER: {
    tone: "modal",
    retryable: false,
    note: "BR-13. Names the assignee.",
  },
  ASSIGNEE_CANNOT_PICK_IT: {
    tone: "inline",
    retryable: false,
    note:
      "BR-12/BR-13, manager only. They picked somebody whose team cannot pick a " +
      "single line of this order. Inline beside the control they just used — " +
      "the next thing they do is choose a different name from the same list.",
  },
  POSITION_NOT_CLAIMABLE: {
    tone: "modal",
    retryable: false,
    note: "Completed or cancelled under them, usually by a 1C update mid-pick.",
  },
  NO_BARCODES: {
    tone: "modal",
    retryable: false,
    note: "BR-61. The row is already disabled; this catches a stale list.",
  },
  SCAN_NOT_EDITABLE: {
    tone: "inline",
    retryable: false,
    note: "BR-75. Scans are voided, never edited.",
  },
  READ_ONLY_VIEW: {
    tone: "inline",
    retryable: false,
    note: "BR-55. All Items is a view. No claim button should have rendered at all.",
  },

  // --- shift state --------------------------------------------------------
  NOT_CLOCKED_IN: {
    tone: "redirect",
    redirectTo: "/clock-in",
    retryable: false,
    note: "BR-70. Everything past clock-in is gated; send them there rather than explaining.",
  },
  ALREADY_CLOCKED_IN: {
    tone: "inline",
    retryable: false,
    note: "Two taps on a slow connection. Harmless — reconcile from /me and carry on.",
  },
  NOT_ON_SHIFT: {
    tone: "inline",
    retryable: false,
    note: "Clock-out without an open shift.",
  },
  HOLDING_POSITION: {
    tone: "modal",
    redirectTo: "held-position",
    retryable: false,
    note: "BR-04. Clock-out while holding. Doc 05 §2.11: a link to the position, not a dead end.",
  },

  // --- authentication -----------------------------------------------------
  INVALID_CREDENTIALS: {
    tone: "inline",
    retryable: true,
    note: "Beside the password field. Never says which of the two was wrong.",
  },
  WRONG_PASSWORD: {
    tone: "inline",
    retryable: true,
    note: "BR-85. The current-password field during a self-service change.",
  },
  NOT_AUTHENTICATED: {
    tone: "redirect",
    redirectTo: "/login",
    retryable: false,
    note: "Session expired, or BR-54 signed this device out when they signed in elsewhere.",
  },
  ACCOUNT_DEACTIVATED: {
    tone: "redirect",
    redirectTo: "/login",
    retryable: false,
    note: "BR-86. Deactivated mid-shift. The login screen must say why, or it reads as broken.",
  },
  MUST_CHANGE_PASSWORD: {
    tone: "modal",
    retryable: false,
    note:
      "A seeded or reset password. `/me` still answers so both apps can show the change " +
      "form; claiming, scanning, and the rest wait until it is replaced.",
  },
  CANNOT_RESET_SELF: {
    tone: "modal",
    retryable: false,
    note:
      "BR-95. Inside the reset dialog. `/people` renders no reset button on your own row " +
      "either — a signed-in manager has the self-service change (BR-85) instead.",
  },
  CANNOT_DEACTIVATE_SELF: {
    tone: "modal",
    retryable: false,
    note:
      "BR-86. Inside the confirm dialog, because that is where the manager is standing. " +
      "`/people` also renders no button on your own row — this is the server half.",
  },
  LAST_MANAGER: {
    tone: "modal",
    retryable: false,
    note:
      "BR-86. Closing the last manager leaves nobody who can administer the app, and " +
      "accounts are never deleted, so the way back is a shell. The message names the fix.",
  },
  FORBIDDEN: {
    tone: "modal",
    retryable: false,
    note: "A picker reaching a manager route. Should be unreachable from the UI.",
  },
  RATE_LIMITED: {
    tone: "inline",
    retryable: true,
    note: "Doc 04 §9. Ten sign-in attempts in fifteen minutes. Show the wait, not a bare refusal.",
  },

  // --- manager actions ----------------------------------------------------
  COMMENT_REQUIRED: {
    tone: "inline",
    retryable: false,
    note: "BR-16 and BR-56. The button should already be disabled; this is the server's net.",
  },
  REASON_REQUIRED: {
    tone: "inline",
    retryable: false,
    note: "BR-29. Same as above, for the flawed-goods reason.",
  },
  PHOTO_REQUIRED: {
    tone: "inline",
    retryable: false,
    note: "BR-29. The photo is the evidence, so it is not optional.",
  },
  COMMENT_UNCHANGED: {
    tone: "inline",
    retryable: false,
    note: "BR-87. Re-forwarding is for an edited comment; the same one twice is a duplicate for 1C.",
  },
  ALREADY_RESOLVED: {
    tone: "inline",
    retryable: false,
    note: "BR-17 resolved it from a 1C update while the queue was open. Refresh the row.",
  },
  ALREADY_DISMISSED: {
    tone: "inline",
    retryable: false,
    note: "A manager already judged it undamaged. Two managers on the same item.",
  },
  ALREADY_WRITTEN_OFF: {
    tone: "inline",
    retryable: false,
    note: "BR-56 is terminal and irreversible. Two managers on the same item.",
  },
  DUPLICATE_ARTICLE: {
    tone: "inline",
    retryable: false,
    note: "BR-39. One pack size per article per barcode.",
  },
  RENUMBER_CYCLE: {
    tone: "inline",
    retryable: false,
    note:
      "BR-89. Two articles pointing at each other make \"what is this called now\" " +
      "unanswerable, and the scanning path would follow the loop on every scan.",
  },
  BARCODE_ALREADY_BOUND: {
    tone: "inline",
    retryable: false,
    note:
      "BR-80. Beside the field, and the message names the article it belongs to — " +
      "which is the whole answer: either the number was mistyped, or two products " +
      "have been given the same code.",
  },
  IMPORT_HAS_REJECTIONS: {
    tone: "inline",
    retryable: false,
    note: "Doc 04 §5.5. Commit stays disabled until zero rejections; the report lists each row.",
  },
  IMPORT_PLAN_CHANGED: {
    tone: "inline",
    retryable: false,
    note:
      "BR-37. The catalogue moved between the check and the confirmation, so the plan " +
      "on screen is not the one that would be written — `supersedes` above is stale. " +
      "Inline beside the report, because the fix is to check the file again, not to retry.",
  },
  PHOTO_PURGED: {
    tone: "inline",
    retryable: false,
    note: "BR-79. Fourteen days. A designed placeholder, not a broken image.",
  },

  // --- validation and not found -------------------------------------------
  VALIDATION_ERROR: {
    tone: "inline",
    retryable: false,
    note: "`details.fields` names each bad field; render beside it, never as one blob.",
  },
  NOT_FOUND: {
    tone: "modal",
    retryable: false,
    note: "Usually deleted by 1C while the screen was open. Send them back to the list.",
  },

  // --- the system, not the person -----------------------------------------
  ONEC_UNAVAILABLE: {
    tone: "banner",
    retryable: true,
    note: "Doc 05 §2.10. Only the stock library depends on 1C; nothing on the picking path does.",
  },
  NON_UTF8_PAYLOAD: {
    tone: "banner",
    retryable: false,
    note:
      "BR-66, and no screen will ever render it: only 1C can trigger it, by " +
      "declaring a charset that cannot hold Georgian. Here because the catalogue " +
      "is complete or it is not — a code with no designed state is the gap this " +
      "map exists to close.",
  },
  INTERNAL_ERROR: {
    tone: "banner",
    retryable: true,
    note: "The only genuinely unexplained one. Everything else here has a reason to give.",
  },
  PDF_RENDERER_UNAVAILABLE: {
    tone: "inline",
    retryable: false,
    note: "WeasyPrint's libraries are absent. Offer the spreadsheet, which does not need them.",
  },

  // --- 1C's own endpoints -------------------------------------------------
  // Neither app calls /api/1c/**. Present so the map stays exhaustive: a code
  // with no presentation is indistinguishable from one somebody forgot.
  INVALID_SIGNATURE: {
    tone: "banner",
    retryable: false,
    note: "BR-66. 1C-only. If this ever renders in a browser, something is badly wrong.",
  },
  IDEMPOTENCY_KEY_REQUIRED: {
    tone: "banner",
    retryable: false,
    note: "1C-only. Their webhook omitted the key that makes a replay safe (doc 04 §7.1).",
  },
  UNKNOWN_EVENT_TYPE: {
    tone: "banner",
    retryable: false,
    note: "1C-only. They sent an event type this system has no handler for (BR-63).",
  },
};

/** Narrow an unknown response body to the error envelope. */
export function isApiErrorBody(body: unknown): body is ApiErrorBody {
  if (typeof body !== "object" || body === null) return false;
  const candidate = (body as { error?: unknown }).error;
  return (
    typeof candidate === "object" &&
    candidate !== null &&
    typeof (candidate as { code?: unknown }).code === "string"
  );
}

/** True when the server sent a code this frontend knows about. */
export function isKnownErrorCode(code: string): code is ErrorCode {
  return Object.hasOwn(ERROR_PRESENTATION, code);
}

/**
 * A failure the app knows how to show. Thrown by the API client so a caller can
 * `catch` it and read the code rather than parsing a response body.
 */
export class ApiError extends Error {
  readonly code: string;
  readonly messageKa: string;
  readonly details: Record<string, unknown>;
  readonly status: number;

  constructor(body: ApiErrorBody, status: number) {
    super(body.error.message);
    this.name = "ApiError";
    this.code = body.error.code;
    this.messageKa = body.error.messageKa;
    this.details = body.error.details ?? {};
    this.status = status;
  }

  /** The message in the language being shown. Both come from the server. */
  text(language: "ka" | "en"): string {
    return language === "ka" ? this.messageKa : this.message;
  }

  /**
   * How to show it.
   *
   * An unrecognised code falls back to a retryable banner rather than throwing:
   * a frontend deployed against a newer backend must still degrade to something
   * a person can read, and the server's own message is already in both
   * languages. The test is what stops this fallback from being load-bearing.
   */
  presentation(): ErrorPresentation {
    if (isKnownErrorCode(this.code)) return ERROR_PRESENTATION[this.code];
    return {
      tone: "banner",
      retryable: true,
      note: "Unknown code — this frontend is older than the backend it is talking to.",
    };
  }
}
