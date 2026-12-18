"""Conditional responses for the polled endpoints. Doc 04 §6.

Revision 2 replaced server-sent events with polling, which is cheaper and more
robust at ten users — but only if the steady state costs almost nothing. Every
polled endpoint therefore answers `304 Not Modified` when the payload is
unchanged, so a phone in a pocket costs one indexed read and a hash.
"""

import hashlib
import json

from rest_framework.response import Response


def etag_for(payload) -> str:
    """A weak-enough tag: the hash of the rendered payload itself.

    Hashing the response rather than tracking `updated_at` columns means the tag
    cannot drift out of step with what the client actually receives.
    """
    body = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return '"' + hashlib.blake2b(body.encode("utf-8"), digest_size=8).hexdigest() + '"'


def conditional(request, payload, *, status: int = 200) -> Response:
    """Return `payload`, or 304 when the client already has this exact body."""
    tag = etag_for(payload)
    if request.headers.get("If-None-Match", "").strip() == tag:
        response = Response(status=304)
    else:
        response = Response(payload, status=status)
    response["ETag"] = tag
    response["Cache-Control"] = "no-cache, private"
    return response
