"use client";

/**
 * Issues where there was stock, but not enough. Doc 05 §3.5, BR-18.
 *
 * BR-18: the picker takes **nothing** and records how many were actually on the
 * shelf. Partial picking is not permitted, so the gap between needed and found
 * is the whole content of the row — and it is what the operator has to correct
 * in 1C.
 */

import { IssueQueue } from "@/components/IssueQueue";

export default function InsufficientIssuesPage() {
  return <IssueQueue type="insufficient_qty" titleKey="issues.insufficient" />;
}
