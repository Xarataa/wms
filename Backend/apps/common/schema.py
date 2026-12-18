"""The one response shape every app shares: the error envelope. Doc 02 §5.3.

`drf-spectacular` emits the document that generates the frontend's TypeScript
types, and it can only describe what it can see. A function-based view returning
a plain dict is invisible to it, so every such endpoint declares its shape with
`@extend_schema` — otherwise a renamed field fails silently at runtime instead
of breaking the frontend build, which is exactly what this arrangement exists to
prevent.

Shapes belonging to one app live in that app's `serializers.py`. Only the error
envelope is genuinely shared, because `apps.common.errors` renders it for every
endpoint in the system.
"""

from rest_framework import serializers


class ErrorDetailSerializer(serializers.Serializer):
    """Doc 02 §5.3: one envelope, both languages, a stable code per rule."""

    code = serializers.CharField()
    message = serializers.CharField()
    messageKa = serializers.CharField()
    details = serializers.DictField(required=False)


class ErrorSerializer(serializers.Serializer):
    error = ErrorDetailSerializer()
