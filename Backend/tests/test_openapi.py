"""The OpenAPI document. Doc 02 §3.4.

This document generates the frontend's TypeScript types, so a field renamed on
the server must break the frontend build rather than fail silently at runtime.
That only holds if the document is complete: an endpoint drf-spectacular cannot
describe is emitted with an empty body and reaches the frontend as `unknown`,
and a colliding operationId becomes `orders_retrieve_2`, which means nothing.
"""

import pytest
from django.urls import get_resolver
from drf_spectacular.generators import SchemaGenerator

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def schema():
    return SchemaGenerator().get_schema(request=None, public=True)


def test_every_api_route_appears_in_the_document(schema):
    """A route missing here is invisible to the frontend build."""
    declared = set()
    for pattern in get_resolver().url_patterns:
        raw = str(getattr(pattern, "pattern", ""))
        if not raw.startswith("api/"):
            continue
        if raw in ("api/schema", "api/docs"):  # the document does not describe itself
            continue
        import re

        declared.add("/" + re.sub(r"<[^:>]+:([^>]+)>", r"{\1}", raw))

    missing = sorted(declared - set(schema["paths"]))
    assert not missing, f"routes absent from the OpenAPI document: {missing}"


def test_every_success_response_has_a_typed_body(schema):
    """An untyped 2xx body generates `unknown` in TypeScript, which defeats the
    entire reason the document exists."""
    untyped = []
    for path, operations in schema["paths"].items():
        for verb, operation in operations.items():
            if verb not in ("get", "post", "put", "patch", "delete"):
                continue
            for code, response in (operation.get("responses") or {}).items():
                if not code.startswith("2") or code == "204":
                    continue
                if not response.get("content"):
                    untyped.append(f"{verb.upper()} {path} -> {code}")

    assert not untyped, f"endpoints with untyped success bodies: {untyped}"


def test_operation_ids_are_unique(schema):
    """Colliding ids are resolved with numeral suffixes, so the generated
    TypeScript name stops describing what it calls."""
    seen = {}
    for path, operations in schema["paths"].items():
        for verb, operation in operations.items():
            if verb not in ("get", "post", "put", "patch", "delete"):
                continue
            key = operation.get("operationId")
            seen.setdefault(key, []).append(f"{verb.upper()} {path}")

    collisions = {k: v for k, v in seen.items() if len(v) > 1}
    assert not collisions, f"operationId collisions: {collisions}"


def test_the_error_envelope_is_one_shape_everywhere(schema):
    """Doc 02 §5.3: one envelope, both languages, a stable code per rule."""
    from apps.common.schema import ErrorSerializer

    fields = set(ErrorSerializer().fields["error"].fields)
    assert fields == {"code", "message", "messageKa", "details"}
