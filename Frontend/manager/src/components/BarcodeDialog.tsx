"use client";

/**
 * One product's barcodes, as 1C holds them. BR-37, BR-61.
 *
 * Read-only. The barcodes and their pack sizes live in 1C; the WMS asks for a
 * product's codes once it is on an order and keeps a copy to scan against. A
 * wrong or missing code is corrected **in 1C**, by whoever maintains products
 * there — this screen used to add and remove codes by hand, and a second place
 * to edit them is a second answer to "which barcode is this".
 *
 * What it is still for: a picker on the phone saying a box will not scan, and
 * a manager checking which codes and pack sizes the warehouse actually knows.
 */

import { useT } from "@wms/shared/i18n/provider";
import type { Article } from "@wms/shared/types";
import { Button, Modal } from "@wms/shared/ui";

export function BarcodeDialog({
  article,
  open,
  onClose,
}: {
  article: Article | null;
  open: boolean;
  onClose: () => void;
}) {
  const t = useT();

  if (!article) return null;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`${t("catalog.manageBarcodes")} — ${article.itemName}`}
      footer={
        <Button variant="secondary" onClick={onClose}>
          {t("common.close")}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        {article.barcodes.length === 0 ? (
          <p className="text-body text-neutral-600">{t("catalog.noBarcodesYet")}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {article.barcodes.map((barcode) => (
              <li
                key={barcode.barcode}
                className="flex items-center gap-3 rounded-[var(--radius-control)] bg-neutral-50 px-3 py-2"
              >
                <span className="font-mono text-body">{barcode.barcode}</span>
                <span className="text-label text-neutral-600">
                  {t("catalog.pack", { multiplier: barcode.multiplier })}
                </span>
              </li>
            ))}
          </ul>
        )}

        <p className="text-label text-neutral-500">{t("catalog.barcodesFrom1c")}</p>
      </div>
    </Modal>
  );
}
