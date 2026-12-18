/**
 * One function per endpoint. Doc 04, doc 05 §1.
 *
 * Every signature takes its shapes from `../types`, which are generated from
 * Django's own serialisers. Nothing here describes a response by hand, so a
 * field renamed on the backend fails to compile rather than arriving as
 * `undefined` on a picker's phone.
 *
 * Paths are written out rather than built from a base constant, because the
 * literal string is what somebody greps for when comparing this against doc 04.
 *
 * Grown as screens need them. An untested wrapper for an endpoint nothing calls
 * is a guess about a shape, and this file is the wrong place to guess.
 */

import type {
  AccountDetail,
  PickerUpdated,
  Activity,
  Article,
  ArticleDepartment,
  ArticleList,
  AssignResponse,
  CreatePickerRequest,
  Department,
  Discrepancy,
  DiscrepancyList,
  DiscrepancyType,
  FlawedItem,
  FlawedList,
  ForceReleaseResponse,
  ManualCompleteResponse,
  ManagerOrderList,
  OrderDetail,
  PriorityResponse,
  LoginRequest,
  LoginResponse,
  ClaimResponse,
  DiscrepancyReport,
  GoodReturnResponse,
  IdentifyResponse,
  MeResponse,
  OrderList,
  PasswordChangeRequest,
  PatchedUpdatePickerRequest,
  PickerDetail,
  PickerList,
  ProductSearch,
  TemporaryPassword,
  ReleaseResponse,
  Report,
  ReturnTaskList,
  ScanResponse,
  TaskCompleted,
  ShiftResponse,
  StockResponse,
} from "../types";
import { API_BASE_URL, request, requestBlob } from "./client";
import { setDeviceToken } from "./token";

// --------------------------------------------------------------------------
// Auth and shift — doc 04 §1
// --------------------------------------------------------------------------

/**
 * BR-54: signing in here signs the previous device out immediately.
 *
 * The response also carries `mustChangePassword`, which gates everything else
 * (BR-85) — a seeded or newly hired account starts with a password a manager
 * chose and typed out loud.
 */
export function login(body: LoginRequest): Promise<LoginResponse> {
  return request<LoginResponse>("/api/auth/login", { method: "POST", body });
}

/**
 * Sign in the way the picker app does, and keep the token it is given.
 *
 * Separate from `login` rather than a flag on it, because forgetting the second
 * half is not a small mistake: the sign-in would succeed, the token would be
 * returned once and dropped, and every request after it would come back
 * "not signed in" — which reads as the password having been wrong.
 *
 * The server sends the token exactly once and stores only its hash, so there is
 * no second chance to ask for it.
 */
export async function loginOnDevice(body: LoginRequest): Promise<LoginResponse> {
  const result = await login({ ...body, issueToken: true });
  setDeviceToken(result.token);
  return result;
}

export async function logout(): Promise<null> {
  try {
    return await request<null>("/api/auth/logout", { method: "POST" });
  } finally {
    // Whatever the server said. If the request failed because the credential
    // was already dead, keeping it here would mean the app starts up sending a
    // token nothing accepts — which looks like a broken app rather than a
    // finished shift. Harmless in the manager app, which has none.
    setDeviceToken(null);
  }
}

/** BR-85. Self-service; a manager cannot set somebody else's password. */
export function changePassword(body: PasswordChangeRequest): Promise<null> {
  return request<null>("/api/auth/password", { method: "POST", body });
}

/**
 * Polled every three seconds. Doc 05 §4: `heldPosition` here is the **only**
 * record of which position a picker holds, and it is never copied into local
 * state — a copy eventually disagrees with a manager's force-release, and the
 * app would let a picker act on a position they no longer have.
 */
export function getMe(signal?: AbortSignal): Promise<MeResponse> {
  return request<MeResponse>("/api/me", { signal });
}

/**
 * A picker's own months. BR-51.
 *
 * Its own request rather than part of `/me`, which every phone polls every
 * three seconds — this is a year of history that changes at most once a day.
 * Readable off shift, unlike the rest of the picker's surface: BR-70 gates
 * warehouse *work*, and looking at your own history is not work.
 */
export function myActivity(months = 12, signal?: AbortSignal): Promise<Activity> {
  return request<Activity>("/api/me/activity", { signal, query: { months } });
}

/**
 * Somebody else's months, for a manager. BR-51.
 *
 * The same figures the picker sees, from the same service function: a manager
 * and a picker looking at one month must see one number, or the conversation
 * about it starts with an argument about the number.
 */
export function pickerActivity(
  userId: number,
  months = 12,
  signal?: AbortSignal,
): Promise<Activity> {
  return request<Activity>(`/api/manager/pickers/${userId}/activity`, {
    signal,
    query: { months },
  });
}

export function clockIn(): Promise<ShiftResponse> {
  return request<ShiftResponse>("/api/shifts/clock-in", { method: "POST" });
}

/** BR-04: refused while holding a position, with `HOLDING_POSITION`. */
export function clockOut(): Promise<ShiftResponse> {
  return request<ShiftResponse>("/api/shifts/clock-out", { method: "POST" });
}

// --------------------------------------------------------------------------
// The picker's own screens — doc 04 §2, doc 05 §2.5
//
// Guarded by `IsClockedIn`, every one of them. BR-70 gates reading the order
// list, not only acting on it: a picker who has not clocked in sees no orders
// at all.
// --------------------------------------------------------------------------

export interface PickerOrderFilters {
  /** Doc 05 §2.5: Active / Past. */
  readonly scope?: "active" | "past";
  /**
   * BR-47 versus BR-55.
   *
   * `team` is the picker's own department share. `all` is **read-only** — the
   * server marks every position unclaimable rather than trusting the client to
   * hide a button, so this cannot become a way to pick another team's items.
   */
  readonly view?: "team" | "all";
  /** Order number, article, or item name. */
  readonly q?: string;
}

export function listOrders(
  filters: PickerOrderFilters = {},
  signal?: AbortSignal,
): Promise<OrderList> {
  return request<OrderList>("/api/orders", {
    signal,
    query: {
      scope: filters.scope,
      view: filters.view,
      // An empty search is not a filter; sending `q=` would make the server
      // match on the empty string rather than skip the clause.
      q: filters.q?.trim() || undefined,
    },
  });
}

/**
 * One order and the positions in it. Doc 04 §2, doc 05 §2.6.
 *
 * `view` is passed through because BR-55 makes the all-items view read-only,
 * and the server is what enforces it — asked with `view=all` it marks every
 * position unclaimable. Dropping the parameter here would quietly turn a
 * look at another team's work into a screen with live claim buttons on it.
 */
export function getOrder(
  orderId: number,
  view: "team" | "all" = "team",
  signal?: AbortSignal,
): Promise<OrderDetail> {
  return request<OrderDetail>(`/api/orders/${orderId}`, {
    signal,
    query: { view: view === "all" ? "all" : undefined },
  });
}

/**
 * Take a position. BR-01, BR-02, BR-12, BR-13, BR-61.
 *
 * Every one of those rules is decided by the server, and the refusals are the
 * interesting part rather than an afterthought: somebody lost the race
 * (`POSITION_ALREADY_HELD`, naming the holder), is already holding something
 * else (`PICKER_ALREADY_HOLDING`), is on the wrong team, is not the person the
 * order was assigned to, or the product has no barcode to scan (`NO_BARCODES`).
 * Each has a designed message in both languages, so the screen shows what came
 * back rather than inventing one.
 */
export function claimPosition(positionId: number): Promise<ClaimResponse> {
  return request<ClaimResponse>(`/api/positions/${positionId}/claim`, { method: "POST" });
}

/**
 * Put a position back. BR-06 — a picker may release their own.
 *
 * Not the same as a manager's force-release, which takes one away from
 * somebody. This is the picker changing their mind, and it voids nothing:
 * whatever they already scanned stays counted.
 */
export function releasePosition(positionId: number): Promise<ReleaseResponse> {
  return request<ReleaseResponse>(`/api/positions/${positionId}/release`, { method: "POST" });
}

/**
 * One scan. BR-03, BR-39, BR-40, BR-72.
 *
 * **This is the only way a quantity ever rises** (BR-03). There is no endpoint
 * that accepts a number a person typed, and the picker's app has no field that
 * could send one.
 *
 * `clientUuid` is what makes a retry safe (doc 02 §9.1): a scan whose response
 * was lost is replayed with the same id and the server returns the *same*
 * result rather than counting the bottle twice. Generated once per physical
 * scan and reused for every attempt at it — a fresh id on retry would be a
 * second bottle as far as the server is concerned.
 *
 * The refusals are the interesting part and each has a designed red state:
 * `WRONG_PRODUCT` (the barcode is another article), `OVER_QUANTITY` (BR-40,
 * and the message names the excess rather than merely refusing),
 * `UNKNOWN_BARCODE`, and `NOT_HOLDER`.
 */
export function recordScan(
  positionId: number,
  barcode: string,
  clientUuid: string,
): Promise<ScanResponse> {
  return request<ScanResponse>(`/api/positions/${positionId}/scan`, {
    method: "POST",
    body: { barcode, clientUuid },
  });
}

/**
 * "I cannot find it." BR-15, BR-75.
 *
 * Needs no scan, which is why it is a way out of a position whose barcode will
 * not read as well as one whose goods are missing. Any scans already recorded
 * are **voided** and the response says how many units to put back on the shelf.
 */
export function reportNotFound(positionId: number): Promise<DiscrepancyReport> {
  return request<DiscrepancyReport>(`/api/positions/${positionId}/not-found`, { method: "POST" });
}

/**
 * "There are fewer than the order asks for." BR-18, BR-75.
 *
 * `qtyFound` is the number on the shelf, **not** a quantity being picked — it
 * goes to a manager and to 1C as a discrepancy, and it never becomes
 * `qtyPicked`. BR-03 is untouched: the scans are voided rather than topped up.
 */
export function reportInsufficient(
  positionId: number,
  qtyFound: number,
): Promise<DiscrepancyReport> {
  return request<DiscrepancyReport>(`/api/positions/${positionId}/insufficient`, {
    method: "POST",
    body: { qtyFound },
  });
}

// --------------------------------------------------------------------------
// Returns — doc 04 §3, doc 05 §2.8
//
// BR-25: a return needs **no original order**. Somebody walks in with a bottle;
// the warehouse takes it back on what the bottle is, not on paperwork nobody
// kept.
// --------------------------------------------------------------------------

/**
 * Resolve a scanned barcode to a product. `422 UNKNOWN_BARCODE` if it cannot.
 *
 * **`key` is the product and `article` is the part number** (BR-90). Post `key`
 * back; show `brand` and `article` to a person. They used to be one field
 * carrying the key, so the returns screen printed `MOBIL~151776`.
 */
export function identifyReturn(barcode: string): Promise<IdentifyResponse> {
  return request<IdentifyResponse>("/api/returns/identify", {
    method: "POST",
    body: { barcode },
  });
}

/**
 * The same product, named instead of scanned. BR-94.
 *
 * **Not every product has a barcode and never will** — accumulators arrive
 * unlabelled. BR-61 refuses to let one be *picked*, which is right: picking
 * promises the box in the hand is the box on the order, and only a scan keeps
 * that promise. Taking one back promises nothing about goods going out, so the
 * same refusal there just loses the record.
 *
 * Every word must match, so `mobil` finds all of them and `mobil 10` narrows to
 * the 10W40s. `total` comes back beside a capped page: a picker who has typed
 * two letters is told to keep typing rather than handed 25 of 400.
 *
 * An empty query answers with nothing rather than the whole catalogue — the
 * first row of which would be one tap from being recorded as a return.
 */
export function searchReturnProducts(
  query: string,
  signal?: AbortSignal,
): Promise<ProductSearch> {
  return request<ProductSearch>(`/api/returns/search?q=${encodeURIComponent(query)}`, {
    signal,
  });
}

/**
 * Sellable stock coming back. BR-26.
 *
 * It goes on the shelf, and that is the whole of it — no photo, no reason. The
 * quantity is in **units**, so a picker returning a twelve-pack sends 12 (BR-58).
 */
export function recordGoodReturn(
  /** The product key — `brand~article` (BR-90), not the part number. */
  product: string,
  qty: number,
  /** Minted once per tap; reused if the response is lost (doc 02 §9.1). */
  clientUuid: string,
): Promise<GoodReturnResponse> {
  return request<GoodReturnResponse>("/api/returns/good", {
    method: "POST",
    body: { article: product, qty, clientUuid },
  });
}

/**
 * Damaged goods. BR-27, BR-29, BR-30.
 *
 * **Two endpoints, one shape, and the difference is not cosmetic.**
 * `customer_return` is stock that never entered the warehouse's count, so
 * writing it off later tells 1C nothing. `shelf_found` was already counted as
 * sellable, so writing it off **reduces 1C's stock** (BR-30). Same form,
 * different consequence, which is why the picker chooses between them
 * deliberately rather than the app inferring it.
 *
 * The photo and the reason are both mandatory (BR-29) and the server refuses
 * without either — `PHOTO_REQUIRED` / `REASON_REQUIRED` — rather than accepting
 * a flawed record nobody can later verify.
 */
export function recordFlawed(
  source: "customerReturn" | "shelfFound",
  /** `product` is the key — `brand~article` (BR-90), not the part number. */
  input: { product: string; qty: number; reason: string; photo: Blob; clientUuid: string },
): Promise<FlawedItem> {
  const form = new FormData();
  form.append("article", input.product);
  form.append("qty", String(input.qty));
  form.append("reason", input.reason);
  form.append("clientUuid", input.clientUuid);
  // A filename is required for Django to treat this as an uploaded file rather
  // than a text field.
  form.append("photo", input.photo, "flawed.jpg");

  return request<FlawedItem>(
    source === "shelfFound" ? "/api/flawed/shelf-found" : "/api/returns/flawed",
    { method: "POST", form },
  );
}

// --------------------------------------------------------------------------
// Return to shelf — doc 04 §3, doc 05 §2.9, BR-19, BR-49, BR-75
//
// The other end of BR-75. Reporting a shortage on a partly scanned position
// voids the scans, and those units are already off the shelf and on somebody's
// trolley — so a task is raised to put them back, and it stays open until
// somebody says they did.
// --------------------------------------------------------------------------

/**
 * Every open task, for anybody. BR-49: **no team filter.**
 *
 * Deliberately not routed by department like picking is. A bottle standing in
 * the wrong place is a problem for whoever walks past it, and making it wait
 * for the oils picker to come back from lunch is how it ends up staying there.
 */
export function listReturnTasks(signal?: AbortSignal): Promise<ReturnTaskList> {
  return request<ReturnTaskList>("/api/return-to-shelf", { signal });
}

/**
 * Mark one done. BR-19: **no scan.**
 *
 * The units were already counted when they were picked; this is a physical
 * chore, not a stock movement, and demanding a scan to confirm putting a bottle
 * back would be ceremony with nothing behind it.
 */
export function completeReturnTask(taskId: number): Promise<TaskCompleted> {
  return request<TaskCompleted>(`/api/return-to-shelf/${taskId}/complete`, { method: "POST" });
}

// --------------------------------------------------------------------------
// Stock library — doc 04 §4, doc 05 §2.10, BR-33, BR-82
// --------------------------------------------------------------------------

/**
 * Search the catalogue and ask 1C what is on the shelf. BR-82.
 *
 * **The only call in this file that depends on 1C being reachable.** Nothing on
 * the picking path does, which is the whole point of BR-82: the warehouse keeps
 * no stock ledger, so there is nothing to drift and nothing to reconcile, and
 * the price of that is one screen that stops working when 1C does. It answers
 * `503 ONEC_UNAVAILABLE`, and only here.
 *
 * It is also the reason a caller should not fire this on every keystroke. Each
 * call is a live lookup for every article the search matched, against a
 * three-second timeout with no retry (doc 04 §7.5).
 *
 * **`unitPrice` is absent for a picker** (BR-33), stripped by the serialiser
 * rather than hidden by the client — so a picker's phone never receives it at
 * all, whatever the screen does with the response.
 */
export function searchStock(query: string, signal?: AbortSignal): Promise<StockResponse> {
  return request<StockResponse>("/api/stock", { signal, query: { q: query.trim() } });
}

// --------------------------------------------------------------------------
// Hiring and firing — doc 04 §5, doc 05 §3.7
//
// BR-86: accounts are deactivated, never deleted. There is no delete function
// here because there is no delete endpoint — every scan, discrepancy and
// write-off points at a person, and the audit trail has to be able to resolve
// the name years later.
// --------------------------------------------------------------------------

export function listPeople(signal?: AbortSignal): Promise<PickerList> {
  return request<PickerList>("/api/manager/pickers", { signal });
}

export function getPerson(userId: number, signal?: AbortSignal): Promise<PickerDetail> {
  return request<PickerDetail>(`/api/manager/pickers/${userId}`, { signal });
}

/**
 * Hire somebody.
 *
 * BR-14 and BR-67 are enforced server-side: two roles only, a picker has
 * exactly one team, a manager has none. The password is checked against
 * Django's validators, so a weak one is refused with `VALIDATION_ERROR` naming
 * the field rather than accepted and hashed.
 */
export function createPerson(body: CreatePickerRequest): Promise<AccountDetail> {
  return request<AccountDetail>("/api/manager/pickers", { method: "POST", body });
}

/**
 * Rename, move between teams, deactivate, or reactivate.
 *
 * Deactivating **signs the person out at once** — the phone in their pocket
 * stops working on its next request, which for the picker app is within three
 * seconds. That is the intended behaviour when somebody leaves, and worth
 * saying plainly in the confirmation dialog.
 */
export function updatePerson(
  userId: number,
  body: PatchedUpdatePickerRequest,
): Promise<PickerUpdated> {
  return request<PickerUpdated>(`/api/manager/pickers/${userId}`, { method: "PATCH", body });
}

/**
 * Issue a temporary password for somebody who has forgotten theirs. BR-95.
 *
 * **The reply contains a live password and there is no way to ask for it
 * again.** Nothing stores it in readable form, so the caller must show it to the
 * manager before the screen moves on; losing it means resetting again, which is
 * cheap and is the right trade against keeping a password somewhere lookupable.
 *
 * The account is unusable until the person replaces it at their next sign-in,
 * and every device it was signed in on is signed out now.
 *
 * `409 CANNOT_RESET_SELF` for your own account — a signed-in person has the
 * self-service change (BR-85), which asks for the current password and so proves
 * it is them.
 */
export function resetPersonPassword(userId: number): Promise<TemporaryPassword> {
  return request<TemporaryPassword>(`/api/manager/pickers/${userId}/reset-password`, {
    method: "POST",
  });
}


// --------------------------------------------------------------------------
// Orders — doc 04 §5.2, doc 05 §3.4
// --------------------------------------------------------------------------

export interface ManagerOrderFilters {
  /** Order number or customer name. */
  readonly q?: string;
  readonly status?: "active" | "completed" | "";
  /** 1C cancels orders explicitly (BR-63); they are hidden unless asked for. */
  readonly includeDeleted?: boolean;
}

export function listManagerOrders(
  filters: ManagerOrderFilters = {},
  signal?: AbortSignal,
): Promise<ManagerOrderList> {
  return request<ManagerOrderList>("/api/manager/orders", {
    signal,
    query: {
      q: filters.q,
      status: filters.status || undefined,
      includeDeleted: filters.includeDeleted ? "true" : undefined,
    },
  });
}

/**
 * One order and its positions, for the manager.
 *
 * Not the picker's `/orders/:id`, which is guarded by `IsClockedIn` and
 * refuses a manager outright. This one marks nothing claimable — a manager does
 * not pick — and includes orders 1C has cancelled, because the list shows them
 * struck through and expanding one has to work.
 */
export function getManagerOrder(orderId: number, signal?: AbortSignal): Promise<OrderDetail> {
  return request<OrderDetail>(`/api/manager/orders/${orderId}`, { signal });
}

/**
 * BR-74. `userId: null` unassigns.
 *
 * Assignment narrows *who* may pick an order; it does not override department
 * routing (BR-13). An oils picker handed a mixed order still receives only the
 * oils positions, so assigning is a preference, not a reassignment of the work.
 */
export function assignOrder(orderId: number, userId: number | null): Promise<AssignResponse> {
  return request<AssignResponse>(`/api/manager/orders/${orderId}/assign`, {
    method: "POST",
    body: { userId },
  });
}

/** BR-08. Urgent orders sort to the top of every picker's list (BR-71). */
export function setOrderPriority(
  orderId: number,
  priority: "normal" | "urgent",
): Promise<PriorityResponse> {
  return request<PriorityResponse>(`/api/manager/orders/${orderId}/priority`, {
    method: "POST",
    body: { priority },
  });
}

/**
 * BR-06. Return a held position to the pool.
 *
 * Voids nothing — whatever was already scanned stays counted — and notifies the
 * picker, who would otherwise watch their lock banner vanish with no
 * explanation.
 */
export function forceRelease(positionId: number): Promise<ForceReleaseResponse> {
  return request<ForceReleaseResponse>(`/api/manager/positions/${positionId}/force-release`, {
    method: "POST",
  });
}

/**
 * BR-88. A manager closes a position that cannot be scanned.
 *
 * **Not a quantity override, and there is no quantity to send.** The position
 * closes at the quantity the order required; what the manager supplies is an
 * authorisation and a reason. BR-03 is untouched — the picker's app has no
 * control that types a number and never will.
 *
 * It answers one situation: the units are at the shelf, they are the right
 * units, and the code will not read. A picker who cannot find the product
 * reports "not found" and one who finds too few reports a shortage; **neither
 * of those needs a scan**, so both are already answerable from the picker's own
 * phone and neither belongs here.
 *
 * The comment is mandatory and the server refuses without it. Every one of
 * these is counted on the dashboard, because a day of them means the scanner,
 * the labels or the catalogue is failing and somebody is working around it one
 * phone call at a time.
 */
export function completeByHand(
  positionId: number,
  comment: string,
): Promise<ManualCompleteResponse> {
  return request<ManualCompleteResponse>(`/api/manager/positions/${positionId}/complete`, {
    method: "POST",
    body: { comment },
  });
}


// --------------------------------------------------------------------------
// The two issue queues — doc 04 §5.3, doc 05 §3.5
//
// Two pages, not one page with a filter: the business asked for them separate,
// and they read differently — a shortage carries quantities, a missing item
// does not.
// --------------------------------------------------------------------------

/** The generated union, not a copy of it: a hand-written one drifts. */
export type IssueType = DiscrepancyType;
export type IssueStatus = "open" | "forwarded" | "resolved";

export function listIssues(
  filters: { type: IssueType; status?: IssueStatus },
  signal?: AbortSignal,
): Promise<DiscrepancyList> {
  return request<DiscrepancyList>("/api/manager/issues", {
    signal,
    query: { type: filters.type, status: filters.status },
  });
}

/**
 * BR-16. The comment is mandatory and the server refuses without it.
 *
 * Forwarding sends the discrepancy to 1C so an operator can correct the order.
 * **There is deliberately no "resolve" endpoint**: BR-17 makes resolution
 * automatic when the matching order update arrives, so a manager never closes
 * one by hand and cannot mark something fixed that was not.
 *
 * BR-87: forwarding again after an edited comment emits a further event rather
 * than colliding with the first.
 */
export function forwardIssue(issueId: number, comment: string): Promise<Discrepancy> {
  return request<Discrepancy>(`/api/manager/issues/${issueId}/forward`, {
    method: "POST",
    body: { comment },
  });
}


// --------------------------------------------------------------------------
// Flawed goods — doc 04 §5.4, doc 05 §3.6
// --------------------------------------------------------------------------

export function listFlawed(
  status?: "recorded" | "written_off",
  signal?: AbortSignal,
): Promise<FlawedList> {
  return request<FlawedList>("/api/manager/flawed", { signal, query: { status } });
}

/**
 * BR-56. Terminal and irreversible, and the comment is mandatory.
 *
 * There is no vendor-return, repair, or discount-resale transition, in the API
 * or in the business (D-12). The register plus the comment is the entire
 * process, which is why the confirmation has to be explicit: nothing undoes
 * this.
 */
export function writeOffFlawed(itemId: number, comment: string): Promise<FlawedItem> {
  return request<FlawedItem>(`/api/manager/flawed/${itemId}/write-off`, {
    method: "POST",
    body: { comment },
  });
}

/**
 * Where to point an `<img>` at a BR-29 photo.
 *
 * `MEDIA_URL` is `None` on the server (doc 02 §5.8): photos live on disk and
 * stream through this guarded view, never as static files. So there is no
 * public URL to construct — only this endpoint, which checks the session and
 * answers `410 PHOTO_PURGED` once BR-79's fourteen days are up.
 *
 * `photoAvailable` on the item says whether it is still there; render the
 * placeholder rather than a broken image when it is false.
 */
export function flawedPhotoUrl(itemId: number): string {
  return `${API_BASE_URL}/api/manager/flawed/${itemId}/photo`;
}

/**
 * The report was mistaken — a manager looked and found nothing wrong.
 *
 * Not a disposal route, so it does not weaken D-12: nothing leaves the
 * warehouse, no stock moves, and 1C is told nothing. BR-30's deduction happens
 * on *write-off* and only for a shelf-found unit, so an item that was never
 * written off has nothing to give back.
 *
 * The comment is mandatory for the same reason as the write-off's: once the
 * item leaves the register, it is the only surviving record of the decision.
 */
export function dismissFlawed(itemId: number, comment: string): Promise<FlawedItem> {
  return request<FlawedItem>(`/api/manager/flawed/${itemId}/not-flawed`, {
    method: "POST",
    body: { comment },
  });
}


// --------------------------------------------------------------------------
// The catalogue — doc 04 §5.5, doc 05 §3.8 and §3.9
//
// Two lists that matter and one that is a search box. `unreviewed` is BR-36's
// safety net: an article 1C has never sent before defaults to `parts`, so until
// somebody confirms it a new oil sits in the wrong team's queue. `no-barcode`
// is risk R-10: those articles block a position the instant one is ordered,
// with a picker standing at the shelf.
// --------------------------------------------------------------------------

/**
 * `shared-article` is BR-90's list: part numbers two manufacturers both use.
 * Nothing is wrong with them. They are worth a manager's eye because they are
 * the only products where an order line's brand has to be read at all.
 */
export type ArticleFilter = "unreviewed" | "no-barcode" | "shared-article" | "all";

/**
 * `total` is how many matched, which is not `articles.length` — the server
 * answers with at most one page. Say so on screen; a truncated list presented
 * as the whole catalogue is how somebody concludes an article does not exist.
 */
export function listArticles(
  filter: ArticleFilter,
  query: string,
  signal?: AbortSignal,
): Promise<ArticleList> {
  return request<ArticleList>("/api/manager/articles", {
    signal,
    query: { filter, q: query || undefined },
  });
}

/**
 * BR-36. Setting the department **is** the review: it marks the article
 * confirmed and clears it off the list, even when the value chosen is the
 * `parts` it already had. Confirming the default is a decision somebody made,
 * which is exactly what the flag records.
 */
export function setArticleDepartment(
  /** The product key, brand and article together — BR-90. */
  article: string,
  department: Department,
): Promise<ArticleDepartment> {
  return request<ArticleDepartment>(`/api/manager/articles/${encodeURIComponent(article)}`, {
    method: "PATCH",
    body: { department },
  });
}

/**
 * BR-46: the department mapping is the warehouse's own record, held nowhere
 * else; the barcodes beside it in the file are the ones the WMS holds from 1C
 * (BR-37), for reading.
 *
 * Fetched with credentials rather than linked, because in development the API
 * is a different origin and a plain link can arrive without the session cookie
 * — which looks like being signed out rather than a download problem.
 */
export function exportCatalog(signal?: AbortSignal): Promise<Blob> {
  return requestBlob("/api/manager/barcodes/export", { signal });
}

// --------------------------------------------------------------------------
// The report — doc 04 §5.6, doc 05 §3.10, BR-33 and BR-43
// --------------------------------------------------------------------------

export interface ReportRange {
  /** Inclusive, `YYYY-MM-DD`, in Tbilisi days (BR-50). */
  readonly from: string;
  readonly to: string;
}

/**
 * The report for a date range. Manager-only (BR-33).
 *
 * Every amount is a **quoted decimal string** and is already post-discount and
 * VAT-inclusive with the VAT part named (BR-43), computed from the price
 * snapshot taken when each order arrived (BR-42) — so an issued report never
 * changes when 1C changes a price.
 *
 * **Render money with `formatMoney`, never `parseFloat`, and add nothing up.**
 * `totals` is summed on the server for exactly that reason: doc 05 §3.10 needs
 * these figures to reconcile line-for-line against a 1C printout, and a total
 * computed in a browser eventually disagrees with the exported spreadsheet over
 * identical data.
 */
export function getReport(range: ReportRange, signal?: AbortSignal): Promise<Report> {
  return request<Report>("/api/manager/reports", {
    signal,
    query: { from: range.from, to: range.to },
  });
}

/** The same figures as a spreadsheet. */
export function exportReportXlsx(range: ReportRange, signal?: AbortSignal): Promise<Blob> {
  return requestBlob("/api/manager/reports/export.xlsx", {
    signal,
    query: { from: range.from, to: range.to },
  });
}

/**
 * The same figures as a PDF.
 *
 * **Answers `501 PDF_RENDERER_UNAVAILABLE` where WeasyPrint's system libraries
 * are absent**, which is every Windows machine — so this is expected on a
 * manager's desktop during development and works on the Linux server. The
 * screen offers the spreadsheet instead rather than reporting a failure, since
 * the spreadsheet carries the same numbers and needs nothing installed.
 */
export function exportReportPdf(range: ReportRange, signal?: AbortSignal): Promise<Blob> {
  return requestBlob("/api/manager/reports/export.pdf", {
    signal,
    query: { from: range.from, to: range.to },
  });
}


/**
 * BR-89: record that 1C renumbered a product, or undo it.
 *
 * 1C renumbers products every few months and the warehouse keeps boxes under
 * the old number long afterwards. The article is the join key (BR-60), so
 * without this the renumbered product arrives as a stranger — unreviewed, no
 * barcodes — while its codes stay on a number nobody orders any more, and a
 * picker holding the right goods is told they have the wrong product.
 *
 * **This is not a loosening of BR-03.** The two numbers are one product, said
 * so deliberately by a manager and audited. Linking two genuinely different
 * products would let a picker scan the wrong thing and be believed, which is
 * why it is a manager-only action and why the screen asks for confirmation.
 *
 * `replacedBy: null` undoes it.
 */
export function linkRenumbered(article: string, replacedBy: string | null): Promise<Article> {
  return request<Article>(`/api/manager/articles/${encodeURIComponent(article)}/renumbered`, {
    method: "POST",
    body: { replacedBy },
  });
}
