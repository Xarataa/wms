"""Development settings. `DJANGO_SETTINGS_MODULE=config.settings.dev`."""

from config.env import env_bool, env_list, env_str
from config.logging import logging_config
from config.settings.base import *  # noqa: F403
from config.settings.base import LOG_FILE, LOG_LEVEL, LOG_RETENTION_DAYS

DEBUG = env_bool("DEBUG", True)

# Plain HTTP on localhost, so the cookies must not demand TLS.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# The Next.js dev servers: picker on 3000, manager on 3001.
#
# Development is the only place these matter. A static export cannot use Next's
# rewrites (they need a Node server), so in development the apps call Django at
# its own address and the browser treats it as cross-origin. In production Caddy
# serves both apps and the API from one origin and none of this applies.
#
# Read from the environment rather than hard-coded. These used to be plain
# lists, which silently overrode the env-driven values in `base.py` — so
# testing on a real phone (doc 02 §11, module 10) meant editing this file,
# and the documented `CORS_ALLOWED_ORIGINS` variable did nothing in the one
# environment where phone testing actually happens.
_DEV_SERVERS = ["http://localhost:3000", "http://localhost:3001"]
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", _DEV_SERVERS)
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", _DEV_SERVERS)

# A human is reading this console, not querying it. Production keeps JSON.
LOGGING = logging_config(
    fmt=env_str("LOG_FORMAT", "plain"),
    level=LOG_LEVEL,
    log_file=LOG_FILE,
    retention_days=LOG_RETENTION_DAYS,
)
