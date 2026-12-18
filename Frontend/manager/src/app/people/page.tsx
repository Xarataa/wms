"use client";

/**
 * People — hiring, moving between teams, and deactivating. Doc 05 §3.7, BR-86.
 *
 * **There is no delete button anywhere, and there will not be one.** Every
 * scan, discrepancy, return and write-off in the database points at a person,
 * and the audit trail has to resolve that name years later. Somebody who leaves
 * is deactivated: the account closes, their device is signed out on its next
 * request, and their history stays exactly where it is. The API has no `DELETE`
 * for this reason, so the absence here is not an omission to be fixed later.
 *
 * BR-14 and BR-67 shape the form: two roles and no third tier, a picker belongs
 * to exactly one team, a manager to none. The server enforces both; the form
 * follows them so the refusal is rare rather than routine.
 *
 * **This screen is also the only way back in for somebody who has forgotten
 * their password** (BR-95). There is no email to send a link to and no phone
 * number on file, so the route is a manager issuing a temporary password and
 * reading it out — which is exactly how the first password reached them when
 * they were hired.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  createPerson,
  listPeople,
  resetPersonPassword,
  updatePerson,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { AccountDetail, ReleasedItem } from "@wms/shared/types";
import {
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  Field,
  Modal,
  SegmentedControl,
  SelectField,
  Spinner,
  Table,
  Td,
  Th,
  Tr,
  announce,
} from "@wms/shared/ui";
import { useState } from "react";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { AppShell } from "@/components/AppShell";
import { PersonDetail } from "@/components/PersonDetail";
import { useSession } from "@/lib/session";

const PEOPLE_QUERY_KEY = ["manager", "people"] as const;

function PeopleScreen() {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();
  // Which of these rows is the person reading the screen (BR-86).
  const { me } = useSession();

  const [hiring, setHiring] = useState(false);
  /**
   * Deactivated accounts are hidden until asked for. BR-86 keeps them — every
   * scan and write-off names a person, and a deleted account would leave those
   * records pointing at nobody — but a list that grows with every leaver buries
   * the people actually working. Hidden is the answer to the clutter; deleted
   * would be the answer to a different question.
   */
  const [showDeactivated, setShowDeactivated] = useState(false);
  const [deactivating, setDeactivating] = useState<AccountDetail | null>(null);
  /**
   * The item deactivation handed back, held until the manager dismisses it.
   *
   * BR-86 releases whatever the person was holding, or the work freezes behind
   * an account nobody can sign into. A force-release tells the picker; there is
   * nobody to tell here, so this is where it gets said — and it matters because
   * any units already collected may still be on the trolley of somebody who has
   * just gone home.
   */
  const [released, setReleased] = useState<ReleasedItem | null>(null);

  /** BR-95: who the manager is about to reset. */
  const [resetting, setResetting] = useState<AccountDetail | null>(null);
  /**
   * The password that came back, with the person it belongs to.
   *
   * **Two separate states, and the person is carried in both, because the two
   * dialogs must not share any.** The first version had the confirmation and
   * the result reading one `resetting`, with one `closeReset` clearing both —
   * and `Modal` fires `onClose` for a dialog closed *programmatically*, not
   * only for one the manager dismissed. So the instant the password arrived and
   * the confirmation closed itself, its own close handler wiped the password
   * that had just been put on screen. It flashed and vanished, and there is no
   * way to ask the server for it again.
   *
   * **Nowhere else in either app is a password held in a variable.** This one
   * is because nothing stores it in readable form; it is cleared when the
   * manager closes the dialog, so it lives exactly as long as they are looking
   * at it.
   */
  const [issued, setIssued] = useState<{ person: AccountDetail; password: string } | null>(
    null,
  );

  const people = useQuery({
    queryKey: PEOPLE_QUERY_KEY,
    queryFn: ({ signal }) => listPeople(signal),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: PEOPLE_QUERY_KEY });

  // BR-14, doc 05 §3.7. The screen listed a picker's team and gave no way to
  // change it, while the API had supported it all along — so a manager moving
  // somebody between oils and parts had nowhere to do it.
  //
  // Safe to do mid-pick, and deliberately not blocked. A held position stays
  // theirs and can still be scanned to completion (only the holder is checked),
  // while `claim_position` reads the *new* team — so somebody moved this
  // morning finishes what is in their hands and takes the other team's work
  // next. Refusing until they were empty-handed would have made a manager wait
  // on a picker to solve a rota problem.
  const setTeam = useMutation({
    mutationFn: ({ id, team }: { id: number; team: "oils" | "parts" }) =>
      updatePerson(id, { team }),
    // Moving somebody between teams changes what work reaches them on their
    // next claim. It fired on the first click and said nothing at all.
    onSuccess: (updated, { team }) => {
      announce(
        t("toast.teamChanged", {
          name: updated.fullName,
          team: t(team === "oils" ? "pickers.teamOils" : "pickers.teamParts"),
        }),
      );
      void refresh();
    },
  });

  const setActive = useMutation({
    mutationFn: ({ id, isActive }: { id: number; isActive: boolean }) =>
      updatePerson(id, { isActive }),
    onSuccess: (updated) => {
      setDeactivating(null);
      // Null on reactivation, and on deactivating somebody empty-handed.
      setReleased(updated.releasedPosition ?? null);
      void refresh();
    },
  });

  const resetPassword = useMutation({
    mutationFn: (person: AccountDetail) => resetPersonPassword(person.id),
    onSuccess: (result, person) => {
      // The confirmation closes and the result opens in its place. They are
      // separate dialogs holding separate state — see `issued` above for the
      // defect that costs.
      setResetting(null);
      setIssued({ person, password: result.password });
      void refresh();
    },
  });

  return (
    <>
      <div className="mb-6 flex items-center justify-between">
        <h1 className="font-display text-title font-semibold">{t("pickers.title")}</h1>
        {/* Opens the form; `hire` at the foot of it is the write. */}
        <Button worksOffline onClick={() => setHiring(true)}>
          {t("pickers.add")}
        </Button>
      </div>

      {people.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : people.isError ? (
        <p className="text-red-700">
          {people.error instanceof ApiError ? people.error.text(language) : t("network.failed")}
        </p>
      ) : people.data.pickers.length === 0 ? (
        <EmptyState
          message={t("orders.empty")}
          action={
            <Button worksOffline onClick={() => setHiring(true)}>
              {t("pickers.add")}
            </Button>
          }
        />
      ) : (
        <>
        <PeopleTable
          people={
            showDeactivated
              ? people.data.pickers
              : people.data.pickers.filter((person) => person.isActive)
          }
          // BR-86, and doc 05 §2.5's argument about BR-55 applied to a second
          // screen: **no button is better than a disabled one.** The server
          // refuses this now (`CANNOT_DEACTIVATE_SELF`), which is where the
          // rule belongs — but a control that is present and always fails
          // teaches a manager that the app is unreliable rather than that the
          // action is not theirs to take.
          selfId={me?.user.id}
          onDeactivate={setDeactivating}
          onResetPassword={(person) => {
            resetPassword.reset();
            setResetting(person);
          }}
          onReactivate={(person) => setActive.mutate({ id: person.id, isActive: true })}
          onChangeTeam={(id, team) => setTeam.mutate({ id, team })}
          busyId={setActive.isPending ? setActive.variables?.id : undefined}
          busyTeamId={setTeam.isPending ? setTeam.variables?.id : undefined}
        />

        {/* Only when there is somebody to show: a toggle for an empty set is a
            question with no answer. */}
        {people.data.pickers.some((person) => !person.isActive) ? (
          <div className="mt-4">
            <Button variant="ghost" onClick={() => setShowDeactivated((shown) => !shown)}>
              {showDeactivated
                ? t("pickers.hideDeactivated")
                : t("pickers.showDeactivated", {
                    count: people.data.pickers.filter((person) => !person.isActive).length,
                  })}
            </Button>
          </div>
        ) : null}
        </>
      )}

      <HireDialog
        open={hiring}
        onClose={() => setHiring(false)}
        onHired={() => {
          setHiring(false);
          void refresh();
        }}
      />

      {/*
        Doc 08 §3.5's last hand-rolled confirmation in this app.

        `destructive`, unlike the picker's release: BR-86 never deletes, so the
        way back from a mistake is another manager — and if there is no other
        manager, a shell. That is what the red is for.

        The server's refusal renders inside the dialog rather than behind it,
        which is what `error` is for and what this hand-rolled version was
        already doing a paragraph lower. `CANNOT_DEACTIVATE_SELF` and
        `LAST_MANAGER` both arrive here, and both say why in the manager's own
        language.
      */}
      <ConfirmDialog
        open={deactivating !== null}
        onClose={() => setDeactivating(null)}
        title={`${t("pickers.deactivate")} — ${deactivating?.fullName ?? ""}`}
        confirmLabel={t("pickers.deactivate")}
        cancelLabel={t("common.cancel")}
        destructive
        busy={setActive.isPending}
        onConfirm={() =>
          deactivating && setActive.mutate({ id: deactivating.id, isActive: false })
        }
        error={
          setActive.isError
            ? setActive.error instanceof ApiError
              ? setActive.error.text(language)
              : t("network.failed")
            : undefined
        }
      >
        {t("pickers.deactivateWarning")}
      </ConfirmDialog>

      {/*
        BR-95, and it is **one dialog in two states** rather than two dialogs.

        Before: what the reset will do. After: the password itself, and nothing
        else — no confirm button, because there is nothing left to decide and a
        second button next to a credential invites a click that dismisses it
        before it has been read.

        Not `destructive`. It takes nothing away that cannot be handed straight
        back by doing it again, and doc 05 §3.6's argument applies: red on a
        recoverable action teaches managers to hesitate over the safe one.
      */}
      <ConfirmDialog
        open={resetting !== null}
        onClose={() => setResetting(null)}
        title={`${t("pickers.resetPassword")} — ${resetting?.fullName ?? ""}`}
        confirmLabel={t("pickers.resetPassword")}
        cancelLabel={t("common.cancel")}
        // Not `destructive`. It takes nothing away that doing it again cannot
        // hand straight back, and doc 05 §3.6's argument holds: red on a
        // recoverable action teaches managers to hesitate over the safe one.
        busy={resetPassword.isPending}
        onConfirm={() => resetting && resetPassword.mutate(resetting)}
        error={
          resetPassword.isError
            ? resetPassword.error instanceof ApiError
              ? resetPassword.error.text(language)
              : t("network.failed")
            : undefined
        }
      >
        {t("pickers.resetPasswordExplain")}
      </ConfirmDialog>

      {/* The answer, in the shape this app already uses for one: a `Modal` with
          nothing to decide, like BR-86's released item above. **Close is the
          only control**, because a second button beside a credential invites the
          click that dismisses it before it has been read. */}
      <Modal
        open={issued !== null}
        onClose={() => setIssued(null)}
        title={`${t("pickers.resetPasswordTitle")} — ${issued?.person.fullName ?? ""}`}
        footer={
          <Button worksOffline onClick={() => setIssued(null)}>
            {t("common.close")}
          </Button>
        }
      >
        <IssuedPassword password={issued?.password ?? ""} />
      </Modal>

      {/* BR-86. Its own dialog rather than a toast: the units may be on the
          trolley of somebody who has just left the building, and that is worth
          an acknowledgement rather than something that fades on its own. */}
      <Modal
        open={released !== null}
        onClose={() => setReleased(null)}
        title={t("pickers.releasedItem")}
        footer={
          // `worksOffline` because it dismisses a dialog. A Close that greys
          // itself when the connection drops is just a broken Close.
          <Button worksOffline onClick={() => setReleased(null)}>
            {t("common.close")}
          </Button>
        }
      >
        <p className="font-medium">{released?.itemName}</p>
        <p className="mt-1 text-label text-neutral-600 tabular-nums">
          {released?.brand ? `${released.brand} · ` : ""}
          {released?.article} · {released?.orderNumber} ·{" "}
          {released?.qtyPicked}/{released?.qtyRequired}
        </p>
        <p className="mt-3 text-label text-neutral-600">{t("pickers.releasedItemHint")}</p>
      </Modal>
    </>
  );
}

/**
 * The temporary password, shown once. BR-95.
 *
 * **Set in a monospaced face at display size**, because this is read aloud
 * across a room and typed on a phone by somebody who cannot see the screen.
 * `tabular-nums` alone would not do it: the characters that get misheard are
 * letters, and the alphabet the server draws from already omits `I`, `O`, `0`
 * and `1` for the same reason. The hyphen is there so it can be said as two
 * halves rather than as eight characters nobody can hold in their head.
 *
 * The copy button is a convenience for a manager who is messaging somebody
 * rather than standing beside them. It is not the primary route and it fails
 * quietly — `navigator.clipboard` is unavailable over plain HTTP, which is
 * exactly how this app is reached on a warehouse LAN today, and a Copy that
 * throws an error beside a password would read as the reset itself having
 * failed.
 */
function IssuedPassword({ password }: { password: string }) {
  const t = useT();
  const [copied, setCopied] = useState(false);

  return (
    <div>
      <p className="text-body text-neutral-700">{t("pickers.resetPasswordDone")}</p>

      {/* `flex-wrap`, and it is not decoration: at `display` size in a
          monospaced face this string plus a button is wider than the dialog on
          a 1280 px screen, and the overflow put a scrollbar under a password
          somebody is reading out. The Copy button drops beneath it instead. */}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <code className="select-all rounded-[var(--radius-control)] bg-neutral-100 px-4 py-3 font-mono text-display font-semibold tracking-wide">
          {password}
        </code>
        <Button
          variant="secondary"
          worksOffline
          onClick={() => {
            void navigator.clipboard
              ?.writeText(password)
              .then(() => setCopied(true))
              .catch(() => setCopied(false));
          }}
        >
          {copied ? t("pickers.resetPasswordCopied") : t("pickers.resetPasswordCopy")}
        </Button>
      </div>

      <p className="mt-3 text-label text-neutral-600">{t("pickers.resetPasswordNext")}</p>
    </div>
  );
}

// --------------------------------------------------------------------------

/**
 * Everybody, or one person, decided by the query string.
 *
 * `/people?id=4` rather than `/people/4` for the same reason a single order is
 * `/orders?id=10002`: both apps are static exports, which can only emit pages
 * they can name at build time, and account ids are not knowable then.
 */
function PeopleRoute() {
  const params = useSearchParams();
  const raw = params.get("id");
  const id = raw === null ? null : Number(raw);

  if (id !== null && Number.isFinite(id)) return <PersonDetail userId={id} />;
  return <PeopleScreen />;
}

export default function PeoplePage() {
  const t = useT();

  return (
    <AppShell>
      {/* `useSearchParams` suspends during the static export, where there is no
          request to read one from. Without this boundary the build fails. */}
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner label={t("common.loading")} />
          </div>
        }
      >
        <PeopleRoute />
      </Suspense>
    </AppShell>
  );
}

/**
 * A picker's team, and the control that moves them between the two. BR-14.
 *
 * Two buttons rather than a dropdown, matching the catalogue's department
 * control: there are exactly two teams, both fit on one line, and the current
 * one is visible without opening anything.
 *
 * **A manager has no team and gets an em dash** — BR-14 gives them none, and
 * the API refuses one, so offering the control would be offering a button that
 * cannot work.
 *
 * **A deactivated account is not moved either.** They hold no work and cannot
 * sign in; putting them on a rota is a decision about somebody who has left.
 */
function TeamControl({
  person,
  busy,
  onChange,
}: {
  person: AccountDetail;
  busy: boolean;
  onChange: (id: number, team: "oils" | "parts") => void;
}) {
  const t = useT();

  if (person.role !== "picker" || person.team === null) return <span>—</span>;
  if (!person.isActive) {
    return (
      <span className="text-neutral-500">
        {person.team === "oils" ? t("pickers.teamOils") : t("pickers.teamParts")}
      </span>
    );
  }

  return (
    <SegmentedControl
      label={t("pickers.team")}
      value={person.team}
      onChange={(team) => onChange(person.id, team)}
      disabled={busy}
      options={[
        // The current team is not offered again: pressing it would send a
        // change that changes nothing.
        { value: "oils", label: t("pickers.teamOils"), disabled: person.team === "oils" },
        { value: "parts", label: t("pickers.teamParts"), disabled: person.team === "parts" },
      ]}
    />
  );
}

function PeopleTable({
  people,
  selfId,
  onDeactivate,
  onReactivate,
  onChangeTeam,
  onResetPassword,
  busyId,
  busyTeamId,
}: {
  people: readonly AccountDetail[];
  /** The signed-in manager, who is one of these rows. */
  selfId?: number;
  onDeactivate: (person: AccountDetail) => void;
  onReactivate: (person: AccountDetail) => void;
  onChangeTeam: (id: number, team: "oils" | "parts") => void;
  onResetPassword: (person: AccountDetail) => void;
  busyId?: number;
  busyTeamId?: number;
}) {
  const t = useT();

  return (
    <Table>
      <thead>
        <tr>
          <Th>{t("pickers.fullName")}</Th>
          <Th>{t("auth.username")}</Th>
          <Th>{t("pickers.role")}</Th>
          <Th>{t("pickers.team")}</Th>
          {/* BR-51: positions, not units. Three windows, per doc 05 §3.7. */}
          <Th align="right">{t("common.today")}</Th>
          <Th align="right">{t("common.week")}</Th>
          <Th align="right">{t("common.month")}</Th>
          <Th>{t("shift.clockIn")}</Th>
          <Th>
            <span className="sr-only">{t("common.confirm")}</span>
          </Th>
        </tr>
      </thead>

      <tbody>
        {people.map((person) => (
          /* Doc 05 §6: never colour alone. A deactivated row is quieter *and*
             the name carries the word — `muted` puts it on a grey ground
             rather than only dimming its ink, which is a change a person who
             cannot pick the grey apart from the black can still see. */
          <Tr key={person.id} muted={!person.isActive}>
            <Td>
              <span className="flex items-center gap-2">
                <span className="font-medium">{person.fullName}</span>
                {/* Deactivated is the only status worth a badge here. Whether
                    somebody still has the password they were given is their own
                    business and there is nothing a manager does about it — the
                    app asks them to change it at their next sign-in. */}
                {person.isActive ? null : (
                  <Badge tone="neutral">{t("pickers.deactivated")}</Badge>
                )}
              </span>
            </Td>
            <Td muted>{person.username}</Td>
            <Td>
              {person.role === "manager" ? t("pickers.roleManager") : t("pickers.rolePicker")}
            </Td>
            <Td>
              <TeamControl
                person={person}
                busy={busyTeamId === person.id}
                onChange={onChangeTeam}
              />
            </Td>
            <Td align="right" numeric>
              {person.stats.today}
            </Td>
            <Td align="right" numeric>
              {person.stats.week}
            </Td>
            <Td align="right" numeric>
              {person.stats.month}
            </Td>
            <Td>{person.clockedIn ? <Badge tone="done">{t("pickers.active")}</Badge> : null}</Td>
            <Td align="right">
              {/* Doc 05 §3.7's detail view. This was a dialog showing twelve
                  months and nothing else — right for the question the user
                  asked at the time, and never the whole of what §3.7 describes.
                  The months are still there, alongside the two signals doc 01
                  §14 says actually mean something. */}
              <Link
                href={`/people?id=${person.id}`}
                className="mr-2 inline-flex min-h-[var(--control-h)] items-center text-label text-red-700 underline underline-offset-4"
              >
                {t("pickers.detail")}
              </Link>
              {/* BR-95. Only on an open account: BR-86 closed the others, and
                  a password would not let them in — the server refuses with
                  `ACCOUNT_DEACTIVATED`, and a button that always fails teaches
                  a manager the app is unreliable rather than that the action is
                  not available. Absent on your own row for the same reason the
                  deactivate button is: you have the self-service change. */}
              {person.isActive && person.id !== selfId ? (
                <Button variant="ghost" onClick={() => onResetPassword(person)}>
                  {t("pickers.resetPassword")}
                </Button>
              ) : null}
              {person.id === selfId ? (
                /* Your own row. Deactivating it revokes the token and deletes
                   the session, so the click would have been the last request
                   this account could make — and BR-86 never deletes, which
                   means the way back is a shell rather than a screen. The word
                   is here so the empty space reads as a rule rather than as a
                   column that failed to render. */
                <span className="text-label text-neutral-500">{t("pickers.you")}</span>
              ) : person.isActive ? (
                <Button
                  variant="ghost"
                  busy={busyId === person.id}
                  onClick={() => onDeactivate(person)}
                >
                  {t("pickers.deactivate")}
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  busy={busyId === person.id}
                  onClick={() => onReactivate(person)}
                >
                  {t("pickers.reactivate")}
                </Button>
              )}
            </Td>
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}

// --------------------------------------------------------------------------

/**
 * One picker's months. BR-51, raised by the user.
 *
 * **The same figures the picker sees in their own profile**, from the same
 * service function on the server. That is deliberate rather than incidental: a
 * manager and a picker looking at one month must see one number, or the
 * conversation about it starts with an argument about the number.
 *
 * A modal rather than a detail page. Doc 05 §3.7 describes a fuller detail view
 * — KPI over time, shift history, recent scans — which does not exist yet; this
 * answers the question that was actually asked without pretending to be that
 * screen.
 */
function HireDialog({
  open,
  onClose,
  onHired,
}: {
  open: boolean;
  onClose: () => void;
  onHired: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();

  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"picker" | "manager">("picker");
  const [team, setTeam] = useState<"oils" | "parts">("oils");

  const hire = useMutation({
    mutationFn: () =>
      createPerson({
        fullName,
        username,
        password,
        role,
        // BR-14: a manager has no team, and sending one is refused.
        team: role === "picker" ? team : null,
      }),
    onSuccess: () => {
      setFullName("");
      setUsername("");
      setPassword("");
      setRole("picker");
      setTeam("oils");
      onHired();
    },
  });

  /**
   * The server names each bad field in `details.fields` (doc 02 §5.4), so the
   * message lands beside the input that caused it rather than as one blob at
   * the top of the form.
   */
  const fieldError = (name: string): string | null => {
    if (!(hire.error instanceof ApiError) || hire.error.code !== "VALIDATION_ERROR") return null;
    const fields = hire.error.details.fields;
    if (typeof fields !== "object" || fields === null) return null;
    const value = (fields as Record<string, unknown>)[name];
    if (value === undefined) return null;
    // `username: "taken"` is the one the server sends as a bare marker rather
    // than a sentence.
    if (value === "taken") return t("pickers.usernameTaken");
    // Django's password validators return a **list**: a weak password can fail
    // several at once. `String(["a.", "b."])` joins them with a bare comma and
    // renders "too common.,only digits." — which is what this did until a
    // manager tried `12345678` and read it.
    if (Array.isArray(value)) return value.map(String).join(" ");
    return String(value);
  };

  const otherError =
    hire.error instanceof ApiError && hire.error.code !== "VALIDATION_ERROR"
      ? hire.error.text(language)
      : hire.isError && !(hire.error instanceof ApiError)
        ? t("network.failed")
        : null;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t("pickers.add")}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button busy={hire.isPending} onClick={() => hire.mutate()}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field
          label={t("pickers.fullName")}
          value={fullName}
          onChange={(event) => setFullName(event.target.value)}
          error={fieldError("fullName")}
          required
        />

        <Field
          label={t("auth.username")}
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          autoComplete="off"
          error={fieldError("username")}
          required
        />

        <Field
          label={t("pickers.temporaryPassword")}
          type="text"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="off"
          error={fieldError("password")}
          // BR-85: shown as text, not dots. A manager has to read this out to
          // the person standing in front of them, and the account is forced to
          // change it on first sign-in anyway.
          hint={t("pickers.mustChangeOnFirstLogin")}
          required
        />

        <SelectField
          label={t("pickers.role")}
          value={role}
          onChange={(value) => setRole(value as "picker" | "manager")}
          options={[
            { value: "picker", label: t("pickers.rolePicker") },
            { value: "manager", label: t("pickers.roleManager") },
          ]}
          error={fieldError("role")}
          required
        />

        {/* BR-14: a picker belongs to exactly one team, a manager to none. The
            field is absent rather than disabled — a disabled control invites
            somebody to wonder what it would do. */}
        {role === "picker" ? (
          <SelectField
            label={t("pickers.team")}
            value={team}
            onChange={(value) => setTeam(value as "oils" | "parts")}
            options={[
              { value: "oils", label: t("pickers.teamOils") },
              { value: "parts", label: t("pickers.teamParts") },
            ]}
            error={fieldError("team")}
            required
          />
        ) : null}

        {otherError ? <p className="text-label text-red-700">{otherError}</p> : null}
      </div>
    </Modal>
  );
}
