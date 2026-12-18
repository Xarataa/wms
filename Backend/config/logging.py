"""Structured JSON logging — doc 02 §11.

Lives at the composition root rather than in an app, for the same reason
`health.py` does: logging is configured by `dictConfig` during `django.setup()`,
**before** the app registry is populated. A formatter imported from `apps.*` at
that moment would drag an app package into settings import, and `apps.common`
must stay a leaf.

Standard library only. A JSON line is `json.dumps` of a dict; a dependency for
that would be a dependency to audit, pin and upgrade for no gain.

**Rotation and multiple processes.** Doc 02 §11 asks for 14-day rotation and
runs three gunicorn workers. `TimedRotatingFileHandler` is *not* safe across
processes — at midnight all three race to rename the same file and lines are
lost. So the split is:

* **gunicorn leaves `LOG_FILE` unset.** JSON goes to stdout, systemd hands it to
  journald, and `MaxRetentionSec` in `deploy/journald-wms.conf` enforces the 14
  days. One writer, no race.
* **cron commands set `LOG_FILE`.** Each runs alone, so in-process rotation is
  safe and `backupCount` enforces the 14 days directly.

Both satisfy the rule; neither corrupts a log file.
"""

import datetime as dt
import json
import logging

# Everything `logging` puts on a record itself. Anything outside this set was
# passed by the caller as `extra=` and belongs in the JSON line — that is what
# makes the logging structured rather than a string with fields glued on.
_RESERVED = frozenset(
    """
    args asctime created exc_info exc_text filename funcName levelname levelno
    lineno module msecs message msg name pathname process processName
    relativeCreated stack_info taskName thread threadName
    """.split()
)


class JsonFormatter(logging.Formatter):
    """One JSON object per line, UTC, keys stable enough to grep and to query.

    `time` is UTC with a `Z` suffix rather than Asia/Tbilisi: operations logs
    are correlated against systemd, Caddy and the host clock, all of which are
    UTC. Doc 02 §5.2's Tbilisi rule is about what *users* read, not what an
    operator greps at 3am.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            # Three workers write to one stream. Without this, interleaved lines
            # cannot be told apart.
            "pid": record.process,
        }

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value

        # `default=str` so an unserialisable extra (a Decimal, a model, a
        # datetime) degrades to its repr instead of losing the whole line to a
        # TypeError raised inside the logging call.
        return json.dumps(payload, ensure_ascii=False, default=str)


def logging_config(
    *,
    fmt: str,
    level: str,
    log_file: str = "",
    retention_days: int = 14,
) -> dict:
    """Build the `LOGGING` dict.

    A function rather than a literal because `dev.py` and `prod.py` differ only
    in `fmt`, and copying a nested dict between them is how the two drift apart.
    """
    formatter = "json" if fmt == "json" else "plain"

    handlers: dict[str, dict] = {
        "console": {"class": "logging.StreamHandler", "formatter": formatter},
    }
    if log_file:
        handlers["file"] = {
            "class": "logging.handlers.TimedRotatingFileHandler",
            "formatter": formatter,
            "filename": log_file,
            "when": "midnight",
            "utc": True,
            # Doc 02 §11: 14-day retention. Safe here only because `LOG_FILE` is
            # for single-process cron commands — see the module docstring.
            "backupCount": retention_days,
            "encoding": "utf-8",
        }

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
            "json": {"()": "config.logging.JsonFormatter"},
        },
        "handlers": handlers,
        "root": {"handlers": list(handlers), "level": level},
        "loggers": {
            # Django logs every 4xx and 5xx here. At the default WARNING these
            # are visible; the point of naming it is to stop `LOG_LEVEL=ERROR`
            # from hiding the 400s that mean a client is sending us rubbish.
            "django.request": {"handlers": list(handlers), "level": "WARNING",
                               "propagate": False},
        },
    }
