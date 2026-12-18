/**
 * Shared UI primitives. Doc 05 §1.
 *
 * Written against the screens that use them, never ahead of them. The picker's
 * 72 px one-handed primary action and the manager's dense keyboard-driven table
 * share a `Button` but almost nothing else — so each of these carries the size
 * and colour rules from doc 05 §2.2 and §6 rather than leaving them to callers.
 */

export * from "./Badge";
export * from "./Button";
export * from "./Card";
export * from "./ConfirmDialog";
export * from "./EmptyState";
export * from "./Field";
export * from "./Icon";
export * from "./Modal";
export * from "./OfflineBanner";
export * from "./SegmentedControl";
export * from "./Spinner";
export * from "./Stepper";
export * from "./surfaces";
export * from "./Table";
export * from "./Toaster";
export * from "./Wordmark";
