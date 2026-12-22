"""FIT header and length checks. The CRC is not verified."""

from mywhoosh_api_client._errors import ResponseError

_HEADER_SIZES = frozenset({12, 14})
_FIT_MARK = b".FIT"
_CRC_SIZE = 2


def check_fit(payload: bytes) -> None:
    """Reject bytes that are not a FIT file with a matching declared length."""
    if _looks_like_xml(payload):
        raise ResponseError("file is not FIT")
    if len(payload) < 12:
        raise ResponseError("file is not FIT")
    header_size = payload[0]
    if header_size not in _HEADER_SIZES or len(payload) < header_size:
        raise ResponseError("file is not FIT")
    if payload[8:12] != _FIT_MARK:
        raise ResponseError("file is not FIT")
    data_size = int.from_bytes(payload[4:8], "little")
    if len(payload) != header_size + data_size + _CRC_SIZE:
        raise ResponseError("FIT file length does not match the header")


def _looks_like_xml(payload: bytes) -> bool:
    stripped = payload.lstrip()
    return stripped.startswith(b"<")
