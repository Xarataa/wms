# Deployment

One small VM. Doc 02 §11: 2 vCPU, 4 GB RAM, 40 GB **local SSD**, €15–25/month.

| File | Goes to | Does |
|---|---|---|
| [`wms.service`](wms.service) | `/etc/systemd/system/` | gunicorn, 3 sync workers, on `127.0.0.1:8000` |
| [`wms-1c.service`](wms-1c.service) | `/etc/systemd/system/` | sends events to 1C and fetches barcodes from it, one process |
| [`Caddyfile`](Caddyfile) | `/etc/caddy/` | HTTPS, reverse proxy, both frontends |
| [`crontab`](crontab) | `crontab -u wms` | the five background jobs |
| [`journald-wms.conf`](journald-wms.conf) | `/etc/systemd/journald.conf.d/wms.conf` | 14-day log retention |
| [`wms.env.example`](wms.env.example) | `/etc/wms/wms.env` (0600, root) | secrets and configuration |
| [`backup-offsite.sh`](backup-offsite.sh) | stays here, cron calls it | nightly copy off the machine |

Every file carries `TODO` where a real domain, IP or address is needed. Search
for it before deploying:

```bash
grep -rn TODO deploy/
```

---

## Three SQLite constraints the host must respect

Doc 02 §11. These are not preferences — the first two corrupt the database.

1. **Local disk only.** SQLite over NFS or SMB corrupts. If the host offers only
   network storage, the database choice has to be revisited, not worked around.
2. **One machine.** Several gunicorn workers on one machine share the file
   safely under WAL and `IMMEDIATE`. Two machines do not.
3. **Photos on disk**, never in the database.

---

## First install

```bash
sudo adduser --system --group --home /srv/wms wms
sudo mkdir -p /srv/wms/{data,media,backups,log} /etc/wms
sudo chown -R wms:wms /srv/wms
```

```bash
sudo -u wms git clone <repo> /srv/wms/repo && sudo -u wms ln -s /srv/wms/repo/Backend /srv/wms/Backend
```

```bash
cd /srv/wms/Backend && sudo -u wms uv sync --no-dev
```

```bash
sudo cp deploy/wms.env.example /etc/wms/wms.env && sudo chmod 600 /etc/wms/wms.env
```

Fill in `/etc/wms/wms.env` — at minimum `SECRET_KEY`, `ALLOWED_HOSTS`,
`ONEC_SHARED_SECRET`. **`config.settings.prod` refuses to start without a real
`SECRET_KEY`**, on purpose: booting with the placeholder would make every
session cookie and CSRF token forgeable, and nothing would look wrong.

```bash
cd /srv/wms/Backend && sudo -u wms DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py migrate
```

```bash
cd /srv/wms/Backend && sudo -u wms DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py collectstatic --noinput
```

The first staff user is created when `wms.service` starts (`bootstrap_admin`).
Set `WMS_ADMIN_USERNAME` / `WMS_ADMIN_PASSWORD` in `/etc/wms/wms.env` if you
do not want the in-source default. Do not use `createsuperuser` — it is
interactive, and a machine with no users cannot open `/admin/` to recover.

Then the config files, in this order:

```bash
sudo cp deploy/wms.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now wms
```

```bash
sudo cp deploy/wms-1c.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now wms-1c
```

```bash
sudo mkdir -p /etc/systemd/journald.conf.d && sudo cp deploy/journald-wms.conf /etc/systemd/journald.conf.d/wms.conf && sudo systemctl restart systemd-journald
```

```bash
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile && sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

```bash
sudo chmod +x deploy/backup-offsite.sh && sudo crontab -u wms deploy/crontab
```

### Prove it works

```bash
curl -s https://wms.example.ge/api/health | jq .
```

`status: "ok"` means the database took a **write** — a read proves almost
nothing on a WAL database; the failure worth catching is a full or read-only
disk. `outboxDepth` climbing with `lastOneCContactAt` frozen means 1C has
stopped accepting events — or `wms-1c` is not running (`systemctl status
wms-1c`).

---

## Every deploy after the first

```bash
cd /srv/wms/repo && sudo -u wms git pull && cd Backend && sudo -u wms uv sync --no-dev
```

```bash
sudo -u wms DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py migrate
```

```bash
sudo -u wms DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py collectstatic --noinput
```

```bash
sudo systemctl reload wms && sudo systemctl restart wms-1c
```

`reload` sends `HUP`, which replaces the workers without dropping the requests
in flight. A picker mid-scan does not notice.

**Take a backup before any deploy that migrates.** `manage.py migrate` on
SQLite rewrites tables; there is no `BEGIN; ALTER; ROLLBACK;` to fall back on.

```bash
sudo -u wms DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py backup_database --verify
```

---

## Logs

JSON, one object per line, in journald.

```bash
journalctl -u wms -f -o cat | jq .
```

```bash
journalctl -u wms --since "1 hour ago" -o cat | jq 'select(.level=="ERROR")'
```

The cron jobs write to `/srv/wms/log/jobs.json` instead, and rotate themselves
at 14 days. They can do that safely because each run is a single process;
gunicorn's three workers cannot, which is why they use journald. The full
reasoning is in [`config/logging.py`](../config/logging.py).

---

## Restoring

Doc 02 §11: *an untested backup is not a backup.* This drill has been run.

```bash
sudo systemctl stop wms-1c wms
```

```bash
gunzip -c /srv/wms/backups/wms-YYYYMMDD-HHMMSS.sqlite3.gz > /srv/wms/data/wms.sqlite3
```

```bash
rm -f /srv/wms/data/wms.sqlite3-wal /srv/wms/data/wms.sqlite3-shm
```

Deleting the `-wal` and `-shm` files matters: they belong to the database that
was just replaced, and leaving them lets SQLite replay a journal that describes
a different file.

```bash
sqlite3 /srv/wms/data/wms.sqlite3 "PRAGMA integrity_check; PRAGMA foreign_key_check;"
```

```bash
sudo chown wms:wms /srv/wms/data/wms.sqlite3 && sudo systemctl start wms wms-1c
```

Photos are **not** in the backup — they live on disk under `MEDIA_ROOT` (doc 02
§11) and need their own copy. Flawed-goods photos older than 14 days are gone
by design (BR-79).

---

## Reaching it from a phone before there is a domain

Module 10's LAN step. No code change — three variables:

```bash
ALLOWED_HOSTS=192.168.1.50 CORS_ALLOWED_ORIGINS=http://192.168.1.50:5173 CSRF_TRUSTED_ORIGINS=http://192.168.1.50:5173 uv run manage.py runserver 0.0.0.0:8000
```

Use the machine's real LAN address, and put the same address in the picker
app's API base URL. Two things will bite:

- **The phone must be on the same Wi-Fi**, and the machine's firewall must
  allow port 8000 inbound. On Windows that is a one-time "allow Python on
  private networks" prompt.
- **No HTTPS means no camera.** Browsers only give `getUserMedia` to secure
  origins, so barcode scanning will not work over plain `http://192.168.x.x`.
  For the doc 02 §3.5 field test — EAN-13 on curved bottles, warehouse
  lighting, real aisle, week 2 — use a tunnel that terminates TLS
  (`cloudflared tunnel --url http://localhost:8000`) or deploy to the VM first.
  Testing the scanner over plain HTTP will look like a scanner failure and is
  not one.
