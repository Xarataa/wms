# The client — frontend

Next.js 16 · React 19 · TypeScript · Tailwind 4 · pnpm workspace

Built to [`../Docs/05-frontend-specification.md`](../Docs/05-frontend-specification.md).
Two applications, one shared layer. They are **separate builds** because their
layouts, input methods and priorities have nothing in common — one is used with
one hand while walking, the other with a mouse at a desk.

```
shared/     types, money, time, i18n, API client, UI primitives
picker/     phone-first PWA        → served at /
manager/    desktop web            → served at /manager/
```

---

## Running it

The backend must be running first, on port 8000:

```bash
cd Backend && uv run manage.py runserver
```

Then, from this directory:

```bash
pnpm install
```

```bash
pnpm dev:picker
```

```bash
pnpm dev:manager
```

| App | Open |
|---|---|
| Picker | <http://localhost:3000> |
| Manager | <http://localhost:3001/manager/> |

**The manager is not at `localhost:3001`.** It is built with
`basePath: "/manager"`, because in production Caddy serves the picker at the
root of the same origin and the two would otherwise fight over `/_next/`. That
prefix applies in development too, so the bare port answers 404. Both `dev:`
scripts print the right address when they start.

Django's development settings allow exactly these two origins; changing a port
means setting `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` in
`Backend/.env`.

## Building

```bash
pnpm build
```

Both apps are **static exports** — `next build` writes plain HTML, CSS and
JavaScript to `picker/out` and `manager/out`, and Caddy serves them. **Nothing
Node runs on the deployed machine.** Doc 02 §2 keeps the VM to as few moving
parts as it can, and there is nothing for a server to render here: every screen
is behind a login and reads live data from Django in the browser.

Two things follow from that, both deliberate:

- **A single order is `/orders?id=10002`, not `/orders/10002`.** A static export
  can only emit pages it can name at build time and order ids are not knowable
  then. Nobody bookmarks a warehouse order.
- **No rewrites in development.** The apps call Django at its own address and
  the browser treats it as cross-origin, which is why the ports above are listed
  in `config/settings/dev.py`. In production Caddy serves both apps and the API
  from one origin and the question does not arise.

## Types come from the backend, never from a keyboard

Doc 02 §3.4. `drf-spectacular` emits the OpenAPI document, `openapi-typescript`
converts it, and the results are committed. One command re-derives everything
from Django — run it after any backend change that touches a serialiser, a URL,
a response shape, or `ERROR_CATALOG`, and commit the result alongside:

```bash
pnpm types:sync
```

```bash
pnpm types:check
```

It also exports the **domain error catalog**, because doc 05 §1 says every
error code maps to a designed state and a generic "something went wrong" is a
bug. `src/api/errors.ts` gives each of the 38 codes a tone, a retry policy and a
reason; a thirty-ninth added in Django fails this check and then the test, which
names it. The error *text* is never translated here — the server sends both
languages already interpolated, because only it knows the holder's name or the
excess quantity.

`types:check` regenerates all three and fails if any differs from what is
committed. Run it in CI. **A field renamed on the server has to break this
build**, not surface as `undefined` on a picker's phone halfway through a shift.
`next build` type-checks across the workspace, so a changed response type stops
the app build too.

## Tests

```bash
pnpm test
```

## Things worth knowing before you change anything

- **The picker signs in with a device token; the manager uses the session
  cookie.** The picker app ships as a downloadable one, and inside that shell
  every call is cross-origin and `SameSite` makes Django's session cookie
  unreliable — so `loginOnDevice` asks for a token and `shared/src/api/token.ts`
  holds it. BR-54 spans both: one live credential per person, of either kind.
  **Token authentication is opt-in per app and must stay that way.** Both apps
  share one origin in production, and therefore one `localStorage`; a manager
  whose browser had once signed a picker in would otherwise send that picker's
  token on every request, and the server checks the token first.
- **Money is a string and stays a string.** The API sends `"150.0000"`; `shared/src/lib/money.ts`
  parses it into `bigint` minor units and never touches a JavaScript `number`.
  **`parseFloat` is a bug**, and a silent one — it is correct on every price
  anyone thinks to test. The module deliberately exports **no arithmetic**:
  every total and VAT figure is computed by the backend under BR-43 and sent
  whole, and a total added up on screen will eventually disagree with the
  exported spreadsheet over the same data.
- **Times render in Asia/Tbilisi**, from `shared/src/lib/time.ts`, never from
  the device's own zone. BR-50 groups orders by the Tbilisi calendar day, so
  `iso.slice(0, 10)` files every evening's orders under the wrong day.
- **The held position is never mirrored in local state.** It is derived from
  `me.heldPosition` (doc 05 §4). A local copy eventually disagrees with a
  manager's force-release, and the app would let a picker act on a position they
  no longer hold.
- **Georgian is the default language and runs 15–20% longer than English.** No
  fixed-width labels; every layout is reviewed with real Georgian strings.
- **Special characters are named constants**, never typed inline — the
  separator, the Lari sign, the minus. One of them silently became the wrong
  character once already, and only a test caught it.

## State of the build

| | |
|---|---|
| Shared layer | money ✅ · time ✅ · types ✅ · i18n ✅ · errors ✅ · API client ✅ · device token ✅ · UI ✅ |
| Manager | complete — all seven screens |
| Picker | sign-in ✅ · password gate ✅ · clock-in ✅ · shell and bottom nav ✅ · lock banner ✅ · orders ✅ · collection ✅ · returns ✅ · return-to-shelf ✅ · profile ✅ · stock ⬜ |
| Tests | 130 in `shared` and 20 in `picker` (BR-72 and the scanner's formats), passing. The screens are covered end to end against a running backend rather than by unit tests. |

The UI primitives were written against the people screen rather than ahead of
it. `Button` carries doc 05 §2.2's sizes as named variants — `lg` is the
picker's 72 px primary action, `sm` is manager-only and must never appear in the
picker app.

**Fonts.** Both apps load Noto Sans Georgian with the `georgian` and `latin`
subsets. The Next.js scaffold ships a Latin-only font, which renders Georgian as
whatever the operating system happens to have, differing between a manager's
desktop and a picker's phone. `next/font` self-hosts it, so nothing depends on
Google being reachable from a warehouse — which also matters for the eventual
native build.
