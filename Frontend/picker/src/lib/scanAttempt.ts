/**
 * One physical presentation of a barcode, and the id that makes a retry of it
 * safe. Doc 02 §9.1, CollectionSheet.
 *
 * The camera can fire the same bottle twice: once, then again after the phone
 * dropped the response. A fresh UUID on the second send is a second bottle as
 * far as the server is concerned, and BR-40 is how that surfaces — a red flash
 * for over-quantity on a count that was already right.
 *
 * Kept out of the React component so the rule can be tested without mounting
 * the camera.
 */

export interface ScanAttempt {
  readonly barcode: string;
  readonly clientUuid: string;
}

/** Reuse the in-flight id when the same barcode is presented again; otherwise mint one. */
export function nextScanAttempt(inFlight: ScanAttempt | null, barcode: string): ScanAttempt {
  if (inFlight !== null && inFlight.barcode === barcode) return inFlight;
  return { barcode, clientUuid: crypto.randomUUID() };
}

/**
 * Whether this read should go to the server at all.
 *
 * Offline is a hard no: D-3 makes the server the authority, and a mutate that
 * cannot leave the phone still trips `busy` and looks like a scanner that ate
 * the box. After a completed position (or a discrepancy) the sheet is closing
 * itself — another scan in that window is how OVER_QUANTITY arrives as a red
 * flash on top of the green one.
 */
export function shouldSendScan(options: {
  busy: boolean;
  locked: boolean;
  online: boolean;
}): boolean {
  return !options.busy && !options.locked && options.online;
}
