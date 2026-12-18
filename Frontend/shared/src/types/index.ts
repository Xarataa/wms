/**
 * The API's shapes, generated from the backend. Doc 02 §3.4, doc 05 §1.
 *
 * `api.d.ts` and `openapi.yml` are **output**, never source. They are produced
 * by `pnpm types:sync` from Django's own serialisers and committed, and
 * `pnpm types:check` fails the build if either has drifted. Editing them by
 * hand describes a server that does not exist.
 *
 * This file only gives the generated schemas readable names, so screens import
 * `MeResponse` rather than `components["schemas"]["MeResponse"]` fifty times
 * over. **Every name below is checked against the generated file by `tsc`** —
 * writing an alias for a schema the backend does not have fails to compile,
 * which is how four invented names were caught while this file was written.
 */

import type { components, operations, paths } from "./api";

export type { components, operations, paths };

type Schemas = components["schemas"];

// --- who is signed in, and what they hold --------------------------------
export type MeResponse = Schemas["MeResponse"];
export type HeldPosition = Schemas["HeldPosition"];
export type Holding = Schemas["Holding"];
export type UserSummary = Schemas["UserSummary"];
export type LoginRequest = Schemas["LoginRequest"];
export type LoginResponse = Schemas["LoginResponse"];
export type PasswordChangeRequest = Schemas["PasswordChangeRequest"];
export type Shift = Schemas["Shift"];
export type ShiftResponse = Schemas["ShiftResponse"];
// BR-51 over calendar months, for a picker's own profile and a manager's view
// of somebody else's. The same shape from the same service, deliberately.
export type Activity = Schemas["Activity"];
export type MonthlyActivity = Schemas["MonthlyActivity"];
export type ShiftRow = Schemas["ShiftRow"];

// --- orders and picking ---------------------------------------------------
export type OrderCard = Schemas["OrderCard"];
export type OrderList = Schemas["OrderList"];
// Unions, tightened when the picker's order list was built (doc 06 §4.5). The
// card turns each of these into a Georgian label or an icon, and a
// `Record<Union, …>` is only a build-time guard while the type is a union.
// Note `Priority` has **three** members: the manager's control offers normal and
// urgent, but `high` exists in the data and has to render.
export type Priority = Schemas["PriorityEnum"];
export type OrderStatus = Schemas["OrderCardStatusEnum"];
export type OrderDetail = Schemas["OrderDetail"];
export type PositionRow = Schemas["PositionRow"];
export type ClaimResponse = Schemas["ClaimResponse"];
export type ReleaseResponse = Schemas["ReleaseResponse"];
export type ScanRequest = Schemas["ScanRequest"];
export type ScanResponse = Schemas["ScanResponse"];
export type InsufficientRequest = Schemas["InsufficientRequest"];
export type DiscrepancyReport = Schemas["DiscrepancyReport"];

// --- return to shelf — BR-49 ----------------------------------------------
export type ReturnTask = Schemas["ReturnTask"];
// Why 1C's change left units loose on a trolley. A union, so the screen that
// turns it into a Georgian sentence cannot miss a case (doc 06 §4.5).
export type ReturnTaskReason = Schemas["ReturnTaskReasonEnum"];
export type ReturnTaskList = Schemas["ReturnTaskList"];
export type TaskCompleted = Schemas["TaskCompleted"];

// --- returns --------------------------------------------------------------
export type IdentifyRequest = Schemas["IdentifyRequest"];
// One shape for a product the picker has settled on, whether they scanned it or
// named it (BR-94). `key` identifies it and goes back to the server; `brand` and
// `article` are the two halves a person reads (BR-90).
export type IdentifyResponse = Schemas["IdentifyResponse"];
export type ProductSearch = Schemas["ProductSearch"];
export type GoodReturnRequest = Schemas["GoodReturnRequest"];
export type GoodReturnResponse = Schemas["GoodReturnResponse"];
export type FlawedItem = Schemas["FlawedItem"];
export type FlawedList = Schemas["FlawedList"];
export type FlawedUploadRequest = Schemas["FlawedUploadRequest"];
export type WriteOffRequest = Schemas["WriteOffRequest"];

// --- discrepancies --------------------------------------------------------
//
// `TypeEnum` is drf-spectacular's name for `DiscrepancyType.choices`. Exported
// under the name the business uses so a screen keying labels off it fails the
// build when a third kind of problem appears (doc 06 §4.5).
export type DiscrepancyType = Schemas["TypeEnum"];

// --- stock library — BR-33, BR-82 -----------------------------------------
export type StockItem = Schemas["StockItem"];
export type StockResponse = Schemas["StockResponse"];

// --- the manager's screens ------------------------------------------------
export type Dashboard = Schemas["Dashboard"];
export type DashboardPicker = Schemas["DashboardPicker"];
export type DashboardOrders = Schemas["DashboardOrders"];
export type DashboardIssues = Schemas["DashboardIssues"];
export type DashboardOutbox = Schemas["DashboardOutbox"];
export type ManagerOrder = Schemas["ManagerOrder"];
export type ManagerOrderList = Schemas["ManagerOrderList"];
export type AssignRequest = Schemas["AssignRequest"];
export type AssignResponse = Schemas["AssignResponse"];
export type PriorityRequest = Schemas["PriorityRequest"];
export type PriorityResponse = Schemas["PriorityResponse"];
export type ForceReleaseResponse = Schemas["ForceReleaseResponse"];
export type ManualCompleteResponse = Schemas["ManualCompleteResponse"];
export type Discrepancy = Schemas["Discrepancy"];
export type DiscrepancyList = Schemas["DiscrepancyList"];
export type ForwardRequest = Schemas["ForwardRequest"];

// --- catalogue ------------------------------------------------------------
// These are named after the fields they came from, qualified by component.
// Aliased here because a screen that turns one of these into a Georgian label
// keys a `Record<Union, string>` off it, and that is only a build-time guard
// while the type is a union rather than `string` (doc 06 §4.5).
export type Department = Schemas["DepartmentEnum"];
export type Article = Schemas["Article"];
// Barcodes come from 1C (BR-37) and the manager only reads them.
export type Barcode = Schemas["Barcode"];
// `onec` for every code asked of 1C; the others are rows from when the WMS kept
// its own catalogue. A union, so a screen that labels them cannot miss a case.
export type BarcodeSource = Schemas["BarcodeSourceEnum"];
export type ArticleList = Schemas["ArticleList"];
export type ArticleDepartment = Schemas["ArticleDepartment"];

// --- reports — BR-43 ------------------------------------------------------
export type Report = Schemas["Report"];
// Summed on the server. Doc 05 §3.10: the figures must reconcile against a 1C
// printout, and a total added up in a browser eventually will not.
export type ReportTotals = Schemas["ReportTotals"];
export type Channel = Schemas["ChannelEnum"];
export type RevenueRow = Schemas["RevenueRow"];
export type MovementRow = Schemas["MovementRow"];

// --- hiring and firing — doc 05 §3.7, BR-86 -------------------------------
// There is no delete, in the API or here. Accounts are deactivated so the audit
// trail can always resolve a name.
export type AccountDetail = Schemas["AccountDetail"];
// BR-95. A live credential, returned once and stored nowhere readable.
export type TemporaryPassword = Schemas["TemporaryPassword"];
export type CreatePickerRequest = Schemas["CreatePickerRequest"];
export type PatchedUpdatePickerRequest = Schemas["PatchedUpdatePickerRequest"];
export type PickerList = Schemas["PickerList"];
export type PickerDetail = Schemas["PickerDetail"];
// What PATCH answers: an account row plus the item deactivation handed back
// (BR-86), which is null every other time.
export type PickerUpdated = Schemas["PickerUpdated"];
export type ReleasedItem = Schemas["ReleasedPosition"];
export type RecentPosition = Schemas["RecentPosition"];
export type Stats = Schemas["Stats"];

// --- cross-cutting --------------------------------------------------------
export type Health = Schemas["Health"];
export type Notification = Schemas["Notification"];
export type NotificationList = Schemas["NotificationList"];
export type PushTokenRequest = Schemas["PushTokenRequest"];
