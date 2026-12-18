"""Structured JSON logging. Doc 02 §11, module 10.

Logging is the class of code that is never exercised until the night it matters,
and a formatter that raises inside a `logger.exception` call swallows the very
error somebody is trying to read. So every branch of the formatter is tested,
including the ones that only fire on bad input.
"""

import json
import logging

import pytest

from config.logging import JsonFormatter, logging_config


def _record(**kwargs) -> logging.LogRecord:
    defaults = {
        "name": "wms.test",
        "level": logging.INFO,
        "pathname": __file__,
        "lineno": 1,
        "msg": "hello",
        "args": (),
        "exc_info": None,
    }
    defaults.update(kwargs)
    return logging.LogRecord(**defaults)


def _emit(record: logging.LogRecord) -> dict:
    return json.loads(JsonFormatter().format(record))


def test_a_log_line_is_one_json_object():
    line = JsonFormatter().format(_record())

    assert "\n" not in line
    assert json.loads(line)["message"] == "hello"


def test_the_line_carries_what_an_operator_greps_by():
    payload = _emit(_record(level=logging.WARNING, msg="outbox stalled"))

    assert payload["level"] == "WARNING"
    assert payload["logger"] == "wms.test"
    assert payload["message"] == "outbox stalled"
    assert payload["time"].endswith("+00:00")


def test_the_process_id_is_present_because_three_workers_share_one_stream():
    """Doc 02 §11 runs three gunicorn workers into the same stdout. Without a
    pid the interleaved lines cannot be told apart, and a single request's
    trail cannot be followed."""
    assert _emit(_record())["pid"] > 0


def test_extra_fields_become_json_keys_rather_than_string_soup():
    """This is the whole point of structured logging: `orderId` must be a field
    that can be queried, not a number embedded in a sentence."""
    record = _record()
    record.orderId = 81301
    record.picker = "gio"

    payload = _emit(record)

    assert payload["orderId"] == 81301
    assert payload["picker"] == "gio"


def test_the_message_is_formatted_before_it_is_serialised():
    """`logger.info("order %s", 81301)` must not leave `%s` in the output."""
    assert _emit(_record(msg="order %s", args=(81301,)))["message"] == "order 81301"


def test_a_traceback_survives_as_a_field():
    try:
        raise ValueError("shelf empty")
    except ValueError:
        import sys

        payload = _emit(_record(level=logging.ERROR, msg="scan failed", exc_info=sys.exc_info()))

    assert "ValueError: shelf empty" in payload["exception"]
    assert payload["message"] == "scan failed"


def test_a_stack_trace_survives_as_its_own_field():
    """`logger.error(..., stack_info=True)` is how a caller asks "how did we
    get here" without an exception. It must not be dropped, and it must not be
    glued into `exception`, where a reader would take it for a crash."""
    record = _record(level=logging.ERROR, msg="claimed twice")
    record.stack_info = "Stack (most recent call last):\n  claim_position"

    payload = _emit(record)

    assert "claim_position" in payload["stack"]
    assert "exception" not in payload


def test_an_unserialisable_extra_degrades_instead_of_losing_the_line():
    """A `Decimal`, a model instance or a `datetime` passed as `extra` would
    raise `TypeError` inside `json.dumps` — *inside the logging call*, which
    means the error being logged disappears along with the line reporting it.
    `default=str` is what stops that."""
    from decimal import Decimal

    record = _record()
    record.amount = Decimal("150.0000")

    assert _emit(record)["amount"] == "150.0000"


def test_georgian_text_is_not_escaped_into_unreadable_codepoints():
    """`ensure_ascii=True` would turn every Georgian log message into
    `\\u10d6...`, which nobody can read and no search finds (doc 02 §5.7)."""
    payload = JsonFormatter().format(_record(msg="ზეთები"))

    assert "ზეთები" in payload


# --------------------------------------------------------------------------
# The config builder
# --------------------------------------------------------------------------


def test_no_log_file_means_stdout_only():
    """The gunicorn case. `config/logging.py`: three workers rotating one file
    race at midnight and lose lines, so the deployed API must not have a file
    handler at all."""
    config = logging_config(fmt="json", level="INFO")

    assert set(config["handlers"]) == {"console"}
    assert config["root"]["handlers"] == ["console"]


def test_a_log_file_rotates_at_the_retention_the_spec_names(tmp_path):
    """The cron case: one process, so in-process rotation is safe. Doc 02 §11
    asks for 14 days."""
    config = logging_config(
        fmt="json", level="INFO", log_file=str(tmp_path / "jobs.json"), retention_days=14
    )
    handler = config["handlers"]["file"]

    assert handler["class"] == "logging.handlers.TimedRotatingFileHandler"
    assert handler["when"] == "midnight"
    assert handler["backupCount"] == 14
    assert handler["utc"] is True


@pytest.mark.parametrize("fmt,expected", [("json", "json"), ("plain", "plain"), ("", "plain")])
def test_the_format_switch_picks_a_formatter_that_exists(fmt, expected):
    """An unknown value must fall back rather than name a formatter the
    `formatters` dict does not define — `dictConfig` raises at startup for
    that, and the app would not boot over a typo in an env file."""
    config = logging_config(fmt=fmt, level="INFO")

    assert config["handlers"]["console"]["formatter"] == expected
    assert expected in config["formatters"]


def test_the_built_config_is_one_django_actually_accepts(tmp_path):
    """`dictConfig` is where a wrong class path or a handler naming an
    undefined formatter surfaces — at startup, in production, not here."""
    import logging.config

    logging.config.dictConfig(
        logging_config(
            fmt="json", level="INFO", log_file=str(tmp_path / "jobs.json"), retention_days=14
        )
    )
    logging.getLogger("wms.test").info("configured", extra={"orderId": 1})

    written = (tmp_path / "jobs.json").read_text(encoding="utf-8")
    assert json.loads(written)["orderId"] == 1

    # Put the suite's own logging back, or every later test writes into tmp_path.
    from django.conf import settings

    logging.config.dictConfig(settings.LOGGING)


def test_client_errors_are_not_hidden_by_a_quiet_log_level():
    """`django.request` is where every 4xx and 5xx lands. Naming it explicitly
    stops `LOG_LEVEL=ERROR` from also silencing the 400s that mean a client is
    sending rubbish — the earliest sign a frontend release is broken."""
    config = logging_config(fmt="json", level="ERROR")

    assert config["loggers"]["django.request"]["level"] == "WARNING"
    assert config["loggers"]["django.request"]["propagate"] is False
