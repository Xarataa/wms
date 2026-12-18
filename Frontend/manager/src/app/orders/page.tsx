"use client";

/**
 * Orders. Doc 05 §3.4.
 *
 * A dense table, because a manager is reading down a column looking for the one
 * row that is wrong — not browsing cards. Every row expands to its positions,
 * which is where force-release lives (BR-06).
 *
 * **Assignment is a preference, not a reassignment of the work.** BR-74 narrows
 * *who* may pick an order; BR-13 still routes each position by department. An
 * oils picker handed a mixed order receives only the oils positions, and the
 * parts remain available to the parts team. Saying "assign" without that in
 * mind leads a manager to expect one person to finish an order they physically
 * cannot.
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  assignOrder,
  listManagerOrders,
  listPeople,
  setOrderPriority,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatDateTime } from "@wms/shared/lib";
import type { AccountDetail, ManagerOrder } from "@wms/shared/types";
import {
  Badge,
  Button,
  EmptyState,
  Icon,
  SegmentedControl,
  Spinner,
  Table,
  Td,
  Th,
  announce,
  inputSurface,
  usePollInterval,
} from "@wms/shared/ui";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { OrderPositions } from "@/components/OrderPositions";

const ORDERS_KEY = ["manager", "orders"] as const;

type StatusFilter = "" | "active" | "completed";

export default function OrdersPage() {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<StatusFilter>("active");
  const [expanded, setExpanded] = useState<number | null>(null);

  /**
   * What the box shows, and what the server is actually asked — two different
   * things, and they were the same one.
   *
   * Every keystroke went straight into the query key, so a new key meant a new
   * query, and a new query is `isPending`: **the whole table was replaced by
   * "Loading…" on each letter.** Typing an order number blanked the screen five
   * times. The input stays instant; the request waits until the typing stops.
   */
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search), 250);
    return () => clearTimeout(timer);
  }, [search]);

  const orders = useQuery({
    queryKey: [...ORDERS_KEY, { query, status }],
    queryFn: ({ signal }) => listManagerOrders({ q: query, status }, signal),
    // Doc 05 §3.1. Slower than the dashboard's three seconds: this is a working
    // list a manager reads, and rows shifting under the cursor mid-click is
    // worse than data ten seconds old.
    refetchInterval: usePollInterval(10_000),
    // The rows already on screen stay there while the next answer is fetched.
    // Without this, changing the status filter blanks the table too — and that
    // one is a single click, so the flash is the whole interaction.
    placeholderData: keepPreviousData,
  });

  // Only pickers can be assigned an order, and only active ones.
  const people = useQuery({
    queryKey: ["manager", "people"],
    queryFn: ({ signal }) => listPeople(signal),
    staleTime: 60_000,
  });
  const assignable: AccountDetail[] = (people.data?.pickers ?? []).filter(
    (person) => person.role === "picker" && person.isActive,
  );

  const refresh = () => queryClient.invalidateQueries({ queryKey: ORDERS_KEY });

  /**
   * Both of these used to say nothing at all.
   *
   * The only evidence that an assignment landed was the row re-rendering after
   * the next poll — up to ten seconds — and to a screen reader there was none.
   * The sentence is built here because only this screen knows which order and
   * which person, and only it knows the language being read.
   */
  const assign = useMutation({
    mutationFn: ({ id, userId }: { id: number; userId: number | null }) => assignOrder(id, userId),
    onSuccess: (_result, { id, userId }) => {
      const order = orders.data?.orders.find((row) => row.id === id);
      const person = assignable.find((candidate) => candidate.id === userId);
      announce(
        person
          ? t("toast.assigned", { order: order?.orderNumber ?? "", name: person.fullName })
          : t("toast.unassigned", { order: order?.orderNumber ?? "" }),
      );
      refresh();
    },
  });

  const priority = useMutation({
    mutationFn: ({ id, value }: { id: number; value: "normal" | "urgent" }) =>
      setOrderPriority(id, value),
    onSuccess: (_result, { id, value }) => {
      const order = orders.data?.orders.find((row) => row.id === id);
      announce(
        t(value === "urgent" ? "toast.priorityUrgent" : "toast.priorityNormal", {
          order: order?.orderNumber ?? "",
        }),
      );
      refresh();
    },
  });

  const failure = assign.error ?? priority.error;

  return (
    <AppShell>
      <div className="mb-6 flex items-center justify-between gap-4">
        <h1 className="font-display text-title font-semibold">{t("orders.title")}</h1>

        <div className="flex items-center gap-3">
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={t("orders.searchPlaceholder")}
            aria-label={t("common.search")}
            className={`min-h-[var(--field-h)] w-72 px-3 text-body ${inputSurface}`}
          />

          <SegmentedControl
            label={t("orders.status")}
            value={status}
            onChange={setStatus}
            options={[
              { value: "active", label: t("orders.statusActive") },
              { value: "completed", label: t("orders.statusCompleted") },
              { value: "", label: t("catalog.all") },
            ]}
          />
        </div>
      </div>

      {failure ? (
        <p className="mb-4 rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
          {failure instanceof ApiError ? failure.text(language) : t("network.failed")}
        </p>
      ) : null}

      {orders.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : orders.isError ? (
        <p className="text-red-700">
          {orders.error instanceof ApiError ? orders.error.text(language) : t("network.failed")}
        </p>
      ) : orders.data.orders.length === 0 ? (
        <EmptyState message={t("orders.empty")} />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>{t("orders.number")}</Th>
              <Th>{t("orders.customer")}</Th>
              <Th>{t("orders.driver")}</Th>
              <Th>{t("orders.progress")}</Th>
              <Th>{t("orders.assignee")}</Th>
              <Th>{t("manager.priority")}</Th>
              <Th>{t("orders.age")}</Th>
              <Th>
                <span className="sr-only">{t("orders.expand")}</span>
              </Th>
            </tr>
          </thead>

          <tbody>
            {orders.data.orders.map((order) => (
              <OrderRows
                key={order.id}
                order={order}
                assignable={assignable}
                expanded={expanded === order.id}
                onToggle={() => setExpanded(expanded === order.id ? null : order.id)}
                onAssign={(userId) => assign.mutate({ id: order.id, userId })}
                onPriority={(value) => priority.mutate({ id: order.id, value })}
                busy={
                  (assign.isPending && assign.variables?.id === order.id) ||
                  (priority.isPending && priority.variables?.id === order.id)
                }
              />
            ))}
          </tbody>
        </Table>
      )}

      {/* The server answers with at most one page. Without this line a manager
          reads a cut-off list as every order there is, and concludes one does
          not exist — the same defect the catalogue screen was fixed for. */}
      {!orders.isPending && !orders.isError && orders.data.total > orders.data.orders.length ? (
        <p className="mt-4 text-label text-neutral-500">
          {t("catalog.showingOf", {
            shown: orders.data.orders.length,
            total: orders.data.total,
          })}{" "}
          {t("catalog.narrowSearch")}
        </p>
      ) : null}

    </AppShell>
  );
}

// --------------------------------------------------------------------------

/**
 * Whether this picker could take a single line of this order. BR-12.
 *
 * The server refuses an assignment that reserves nothing — an oils-only order
 * handed to a parts picker locks nothing, so the manager believes the work is
 * allocated while the assignee never sees it, which is exactly what the user
 * hit. Offering the name and then refusing it reads as a broken control, so the
 * list simply does not carry names the rules will turn down. The refusal stays
 * on the server: this is the courtesy, not the rule.
 */
function canPick(person: AccountDetail, order: ManagerOrder): boolean {
  // **A field the server has not sent must not take the screen down.** The
  // generated types say this one is always there, and against a matching
  // backend it is — but a newer build in front of an older API is exactly what
  // a half-finished deploy looks like, and it is what a dev server started with
  // `--noreload` looks like all day. Reading `.some` off `undefined` turned the
  // whole orders screen into a runtime error, which is a worse failure than the
  // one it was guarding against.
  //
  // Degrading to "offer everybody" is safe: the refusal lives on the server
  // (`ASSIGNEE_CANNOT_PICK_IT`), and this filter is only the courtesy of not
  // showing a name that will be turned down.
  if (!Array.isArray(order.departments)) return true;

  return order.departments.some((department) => department === person.team || department === "both");
}

function OrderRows({
  order,
  assignable,
  expanded,
  onToggle,
  onAssign,
  onPriority,
  busy,
}: {
  order: ManagerOrder;
  assignable: readonly AccountDetail[];
  expanded: boolean;
  onToggle: () => void;
  onAssign: (userId: number | null) => void;
  onPriority: (value: "normal" | "urgent") => void;
  busy: boolean;
}) {
  const t = useT();
  const urgent = order.priority === "urgent";
  const done = order.positionsCompleted >= order.positionsTotal && order.positionsTotal > 0;

  return (
    <>
      <tr
        className={[
          // Matches `Tr`'s rule. This row is still hand-rolled because it
          // expands to its positions, which `Table` deliberately does not
          // model — so the one value it shares has to be kept in step by hand.
          "border-b border-neutral-200",
          // BR-63: 1C cancels explicitly. A cancelled order is struck through
          // rather than hidden, because a manager who saw it an hour ago needs
          // to find out what happened to it.
          order.isDeleted ? "text-neutral-500 line-through" : "",
        ].join(" ")}
      >
        <Td>
          <span className="flex items-center gap-2">
            <span className="font-medium tabular-nums">{order.orderNumber}</span>
            {urgent ? <Badge tone="urgent">{t("orders.priorityUrgent")}</Badge> : null}
            {/* BR-10, BR-11: several orders for one distributor on one day are
                one task to a picker but stay distinct orders to the system.
                Keyed on the *membership*, not on `groupKey` — every distributor
                order has a key whether or not anything shares it. */}
            <GroupChip order={order} />
            {order.isDeleted ? <Badge tone="neutral">{t("orders.deleted")}</Badge> : null}
          </span>
        </Td>

        <Td>{order.customerName}</Td>

        <Td muted>{order.channel === "shop" ? t("orders.shop") : (order.driverName ?? "—")}</Td>

        <Td>
          {/* A bar beside the figures, so the column can be scanned rather than
              read. Nine rows of "1 / 3" all look alike; nine bars do not, and
              the stalled row is the one a manager is looking for. The numbers
              stay — the bar is the second channel, not a replacement. */}
          <span className="flex items-center gap-2">
            <span
              className="h-1.5 w-14 shrink-0 overflow-hidden rounded-full bg-neutral-200"
              role="progressbar"
              aria-valuenow={order.positionsCompleted}
              aria-valuemin={0}
              aria-valuemax={order.positionsTotal}
            >
              <span
                className={`block h-full rounded-full ${done ? "bg-done-600" : "bg-neutral-900"}`}
                style={{
                  width: `${
                    order.positionsTotal > 0
                      ? Math.round((order.positionsCompleted / order.positionsTotal) * 100)
                      : 0
                  }%`,
                }}
              />
            </span>
            <span className={`tabular-nums ${done ? "font-medium text-done-700" : ""}`}>
              {order.positionsCompleted} {t("common.of")} {order.positionsTotal}
            </span>
          </span>
        </Td>

        <Td>
          {/* BR-74. Narrows who may pick it; BR-13 still routes each position
              by department, so this never moves work between teams. */}
          {/*
            Fifteen boxed dropdowns made a working list look like a form to
            fill in, and the eye had nowhere to rest: every row shouted the
            same control at the same weight, whether anybody was collecting the
            order or not.

            It is still one click to change — the same `<select>`, keyboard and
            all — but it carries its frame only on hover and focus. Assigned
            rows read as a name; unassigned ones stay grey and say "nobody",
            which is the row a manager is actually scanning for.

            The label names the order too. Fifteen controls all announcing
            "Collecting" told a screen-reader user nothing about which one they
            had landed on.
          */}
          <select
            value={order.assignedToId ?? ""}
            disabled={busy || order.isDeleted}
            aria-label={t("orders.assigneeFor", { order: order.orderNumber })}
            onChange={(event) =>
              onAssign(event.target.value ? Number(event.target.value) : null)
            }
            /*
              This control carries no frame until you reach for it — fifteen
              boxed dropdowns made a working list read as a form. A border would
              appear and disappear *in the box model*, so every row under the
              pointer would shift by two pixels; a ring is drawn outside it and
              does not.

              **The frameless rest state survives a WCAG 1.4.11 review, and it
              was checked rather than assumed.** A design review called this
              control "invisible at rest" and wanted a resting ring on it. It is
              not invisible: `appearance` is `auto` here, so the browser draws
              its own dropdown arrow, and that arrow is the visual information
              identifying this as a control. A resting ring would add a second
              affordance and cost the design its whole reason for existing.

              What the review was right about is the frame *once it appears*.
              `neutral-300` measured 1.42:1, so the hover state was announcing
              itself below the floor its own appearance implies. It is
              `control-edge` now, and needs no `eslint-disable` — the ban is on
              `ring-neutral-*`, and the reason for the ban is what this uses.

              Keyboard focus is separate and was already right: the global
              `:focus-visible` outline in `theme.css` is red-600 at 4.49:1.
            */
            className={[
              // `--control-h`, not `min-h-8`. 32 px was this control writing its
              // own height, four under the manager's floor (doc 08 §2).
              "min-h-[var(--control-h)] max-w-40 rounded-[var(--radius-control)] border-0 bg-transparent px-2 text-label",
              "ring-1 ring-transparent ring-inset",
              "hover:bg-white hover:ring-control-edge focus:bg-white focus:ring-control-edge",
              order.assignedToId === null ? "text-neutral-500" : "font-medium text-neutral-900",
              "disabled:text-neutral-400 disabled:hover:bg-transparent disabled:hover:ring-transparent",
            ].join(" ")}
          >
            <option value="">{t("orders.nobody")}</option>
            {assignable.filter((person) => canPick(person, order)).map((person) => (
              <option key={person.id} value={person.id}>
                {person.fullName}
              </option>
            ))}
          </select>
        </Td>

        <Td>
          {/*
            BR-08. Urgent rises to the top of every picker's list (BR-71).

            This was a button whose label was its own state: a row reading
            "Normal" gave no way to tell whether that was the current priority
            or the thing about to happen. It is a toggle now — the label is the
            state being switched and `aria-pressed` says whether it is on, which
            is the only reading of it that is not ambiguous.
          */}
          <Button
            variant={urgent ? "danger" : "secondary"}
            aria-pressed={urgent}
            busy={busy}
            disabled={order.isDeleted}
            onClick={() => onPriority(urgent ? "normal" : "urgent")}
          >
            <Icon name="urgent" />
            {t("orders.priorityUrgent")}
          </Button>
        </Td>

        <Td muted>
          <span className="whitespace-nowrap">{formatDateTime(order.receivedAt)}</span>
        </Td>

        <Td align="right">
          <Button variant="secondary" onClick={onToggle} aria-expanded={expanded}>
            {expanded ? t("orders.collapse") : t("orders.expand")}
          </Button>
        </Td>
      </tr>

      {/* The expanded detail belongs to the row above it, so neither carries a
          rule between them — that is what `divided` is for, and the panel sets
          its own padding rather than the row rhythm. */}
      {expanded ? (
        <tr>
          <td colSpan={8} className="bg-neutral-50 px-4 py-4">
            <OrderPositions orderId={order.id} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

/**
 * Which orders this one is grouped with. BR-10, BR-11.
 *
 * **It names them rather than counting them.** A chip reading "2 orders
 * grouped" is unambiguous with one group on screen and useless with three —
 * every row says the same thing, and the only way to tell which pairs belong
 * together is to compare them one at a time.
 *
 * Long groups truncate to two numbers and a count, and **the chip opens** to
 * show the rest in place. It used to put them in a `title`, which the user
 * pointed out is no answer at all: a tooltip is invisible on a touchscreen,
 * skipped by a keyboard, unreliable for a screen reader, and on a group of
 * seven the row said `+5` and gave no way to find out which five. A chip that
 * summarises something a manager cannot then read is decoration.
 *
 * Opening in place rather than in a panel is deliberate. The question — *which
 * orders are these?* — is answered by numbers a manager compares against the
 * rows already on screen, and a panel covers exactly those rows.
 */
function GroupChip({ order }: { order: ManagerOrder }) {
  const t = useT();
  const [open, setOpen] = useState(false);

  // Itself excluded: the row already carries its own number, and repeating it
  // costs the space the useful part needs.
  const others = order.groupOrderNumbers.filter((number) => number !== order.orderNumber);
  if (others.length === 0) return null;

  const shown = others.slice(0, 2);
  const hidden = others.length - shown.length;
  const summary =
    t("orders.groupedWithOthers", { numbers: shown.join(", ") }) +
    (hidden > 0 ? ` ${t("orders.andMore", { count: hidden })}` : "");

  // Nothing is hidden on a group of three, so there is nothing to open. A
  // control that expands to show what it already says is a control that
  // teaches people not to press it.
  if (hidden === 0) {
    return <Badge tone="neutral">{summary}</Badge>;
  }

  return (
    <span className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={() => setOpen((was) => !was)}
        aria-expanded={open}
        className={
          // `--target-min`, not `--control-h`. This chip has a non-interactive
          // twin — the `Badge` returned above when there is nothing to expand —
          // and the two sit in the same column on adjacent rows at 20.8 px. A
          // 36 px pill beside a 20.8 px one reads as a bug; 24 px is the WCAG
          // floor and keeps them one family. It was 22.8 px.
          "inline-flex min-h-[var(--target-min)] items-center gap-1 rounded-full border px-2 py-0.5 text-meta " +
          "border-neutral-300 bg-neutral-100 text-neutral-700 " +
          "cursor-pointer hover:bg-neutral-200 " +
          // The app's focus ring, rather than a second one this chip invented.
          "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
        }
      >
        {open ? t("orders.groupedWithAll", { numbers: others.join(", ") }) : summary}
        {/* A caret, because a chip that opens has to look unlike one that does
            not — the two sit in the same column on adjacent rows. */}
        <span aria-hidden className="text-neutral-500">
          {open ? "▴" : "▾"}
        </span>
      </button>
    </span>
  );
}
