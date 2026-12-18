#!/bin/sh
#
# What the API container does before it serves anything.
#
# This was three lines inlined into docker-compose.yml and is a file because the
# middle step is a decision rather than a command: whether this machine gets
# demonstration data. That is worth a name, a default, and somewhere to write
# down why — none of which fit in a YAML string.
#
# `set -e`: every step below is a precondition for the next. A failed migration
# followed by a gunicorn that starts anyway gives you a running server answering
# every request with a missing-table error, which reads as an application bug.
set -e

echo "→ migrate"
python manage.py migrate --noinput

# The whole reason a fresh machine used to be unusable. `migrate` creates tables
# and no rows; BR-67 allows no self-registration; accounts are created by a
# manager from the manager app, which requires already being one. The login
# screen refused every password because there was no password in existence, and
# nothing on screen could say so.
#
# Idempotent, and it never touches an existing account's password — so this is
# safe on every start, not just the first.
echo "→ bootstrap_admin"
python manage.py bootstrap_admin

# WMS_SEED — what else this machine starts with. Default `demo`, because the
# default is what a laptop gets and an empty warehouse demonstrates nothing.
#
#   demo     the eight-picker team, the fake 1C catalog, and three orders
#   accounts the team and nothing else — real data is arriving from 1C
#   none     just the admin account above
#
# Seed is not a door. If it fails, gunicorn still starts: the superuser already
# exists, and Django admin is how an operator creates everyone else.
seed_or_warn() {
	if python manage.py "$@"; then
		return 0
	fi
	echo "WARNING: seed failed; starting anyway so /admin stays reachable." >&2
}

case "${WMS_SEED:-demo}" in
	demo)
		echo "→ seed (demo: team, fake 1C catalog, 3 orders)"
		seed_or_warn seed --with-catalog --orders 3
		;;
	accounts)
		echo "→ seed (accounts only)"
		seed_or_warn seed
		;;
	none)
		echo "→ seed skipped (WMS_SEED=none)"
		;;
	*)
		echo "WMS_SEED must be demo, accounts or none — got '${WMS_SEED}'." >&2
		exit 1
		;;
esac

# Unconditional, and DEBUG has nothing to do with it.
#
# `django.contrib.staticfiles` serves files under `runserver` and nowhere else —
# that handler is installed by the `runserver` command, not by the WSGI
# application — so under gunicorn nothing in this container serves /static/ at
# any value of DEBUG. Caddy does, from the volume this writes to.
#
# The symptom of missing it is not a 500 anybody would investigate: /admin/
# comes back as unstyled HTML, which reads as the admin panel being broken or
# not really there at all.
echo "→ collectstatic"
if ! python manage.py collectstatic --noinput; then
	echo "WARNING: collectstatic failed; admin will look unstyled but still run." >&2
fi

echo "→ gunicorn"
# Three *sync* workers, the same shape as deploy/wms.service. Async workers
# would let one process hold several write transactions at once.
exec gunicorn config.wsgi:application \
	--bind 0.0.0.0:8000 \
	--workers 3 \
	--worker-class sync \
	--timeout 60 \
	--graceful-timeout 30 \
	--reload \
	--access-logfile - \
	--error-logfile -
