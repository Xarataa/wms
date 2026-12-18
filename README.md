# WMS — warehouse management system

A warehouse management system for a parts-and-oils distributor with eight pickers and two managers. Orders arrive from the company's 1C accounting system; a picker collects them on a phone by scanning barcodes; a manager follows the whole floor from a desk. It replaces paper pick sheets and hand-built spreadsheets.

Two applications on one backend:

- **Picker app** (phone, installable PWA): today's orders, scan-to-pick with the camera, returns, stock lookup.
- **Manager app** (desktop web): live floor view, orders and priorities, issues and discrepancies, staff, products, reports with Excel and PDF export.

| Manager: dashboard | Manager: orders |
|---|---|
| ![Manager dashboard: pickers on shift, order counts and alerts](Docs/screenshots/manager-dashboard.jpg) | ![Manager order list with pickers, progress and priority](Docs/screenshots/manager-orders.jpg) |

| Manager: reports | Picker: orders | Picker: one order |
|---|---|---|
| ![Report with revenue, VAT and stock movement](Docs/screenshots/manager-reports.jpg) | <img src="Docs/screenshots/picker-orders.jpg" width="240" alt="Picker's order list on a phone"> | <img src="Docs/screenshots/picker-order.jpg" width="240" alt="Order lines ready to pick"> |

*The interface is available in English and Georgian. Product and customer names come from 1C in Georgian; all data shown is a generated demo warehouse.*

## Highlights

- **93 numbered business rules** (`BR-01` … `BR-97`) written before the code, cited in the code, and nearly all covered by a test named after them.
- **942 backend tests**, **245 frontend tests**, CI on every push.
- **57 typed API endpoints**: an OpenAPI contract generates the TypeScript types both apps use, so the frontend cannot drift from the backend.
- **Barcode scanning in the browser** (ZXing) with clear accept/reject feedback, including the case where two brands print the same part number.
- **Safe concurrent picking**: two pickers can never claim the same line, tested against a real database.
- **1C integration** through an outbox: events are sent in order and retried until accepted; a fake 1C runs locally so everything works without the real system.
- **Production setup**: Docker Compose (PostgreSQL, gunicorn, sync worker, Caddy), systemd units, off-site backups, structured logs.

## Tech stack

| Part | Tools |
|---|---|
| Backend | Python 3.13, Django 5.2, Django REST Framework, uv, pytest |
| Database | PostgreSQL in production, SQLite for development and tests |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, pnpm workspace, Vitest |
| Scanning | ZXing (camera barcode reading in the browser) |
| Reports | Excel (openpyxl) and PDF export |
| Ops | Docker Compose, Caddy, gunicorn, systemd, GitHub Actions |

## How it fits together

```
  Picker phone (PWA)      Manager desktop
          \                    /
           \                  /
            Django REST API  ── outbox worker ──►  1C accounting
                  │          ◄── barcodes, orders ──
            PostgreSQL
```

## Project layout

```
Backend/    Django project: apps for accounts, catalog, orders, picking, returns, reports, integration
Frontend/   pnpm workspace: picker/ (phone app), manager/ (desktop app), shared/ (UI, types, i18n)
Docs/       the specifications the system was built from (business rules, API, data model, screens)
docker/     container entrypoints and local Caddy config
```

## Run it

### With Docker

```bash
docker compose up --build
```

| | | |
|---|---|---|
| Picker | http://localhost/ | `gio` / `change-me-2026` |
| Manager | http://localhost/manager/ | `admin` / `change-me-2026` |

The API container migrates, creates the admin, and seeds a demo warehouse. Every account must change its password at first sign-in. Set `WMS_ADMIN_PASSWORD` to choose your own.

### Without Docker

Backend (see [`Backend/README.md`](Backend/README.md)):

```bash
cd Backend
uv sync
uv run manage.py migrate
uv run manage.py bootstrap_admin
uv run manage.py seed --with-catalog
uv run manage.py seed_demo
uv run manage.py runserver
```

Frontend (see [`Frontend/README.md`](Frontend/README.md)):

```bash
cd Frontend
pnpm install
pnpm dev:picker     # http://localhost:3000
pnpm dev:manager    # http://localhost:3001/manager/
```

## Documentation

| | |
|---|---|
| [`01-business-process.md`](Docs/01-business-process.md) | How the warehouse works and the 93 business rules |
| [`02-technical-specification.md`](Docs/02-technical-specification.md) | Architecture, deployment, the 1C boundary |
| [`03-database-schema.md`](Docs/03-database-schema.md) | Tables, constraints, indexes |
| [`04-api-specification.md`](Docs/04-api-specification.md) | All API endpoints |
| [`05-frontend-specification.md`](Docs/05-frontend-specification.md) | Every screen in both apps |
| [`06-build-status.md`](Docs/06-build-status.md) | Build log: decisions, bugs found and how |
| [`07-1c-integration-brief.md`](Docs/07-1c-integration-brief.md) | What the 1C side has to build |
| [`08-frontend-redesign.md`](Docs/08-frontend-redesign.md) | The shared UI rules |

## About

Built by Giorgi Kharatishvili with AI-assisted programming (Claude Code), from interviews with the warehouse to a tested system. Company names, people and customers in the sample data are made up.

See also [PockFit](https://github.com/Xarataa/pockfit) (live fitness coaching app) and [Car Rental](https://github.com/Xarataa/car-rental).

This is a portfolio copy. See [LICENSE](LICENSE): you may read the code, not reuse it.
