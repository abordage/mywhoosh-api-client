"""Parse free custom workout slots."""

from __future__ import annotations

from mywhoosh_api_client._errors import ResponseError
from mywhoosh_api_client._payload import checked_envelope, json_object
from mywhoosh_api_client._steps import folded_object

CREDITS_PATH = "/api/v2/client/my-credits"
_KIND = "credits"
_FIELD = "CurrentCredits"


def parse_free_workout_slots(content: bytes) -> int:
    """Return ``data.CurrentCredits``. A boolean is not an integer."""
    payload = checked_envelope(json_object(content, _KIND), _KIND)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError(f"{_KIND} response is incomplete: data")
    fields = folded_object(data)
    if "currentcredits" not in fields:
        raise ResponseError(f"{_KIND} response is incomplete: {_FIELD}")
    value = fields["currentcredits"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"{_KIND} response is incomplete: {_FIELD}")
    return value
