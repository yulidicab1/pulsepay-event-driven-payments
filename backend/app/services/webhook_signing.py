"""PulsePay v1: HMAC-SHA256(timestamp + '.' + exact UTF-8 body).

The immutable event ID is authenticated inside the body; the separate ID header
must match it. Replay freshness and durable receiver deduplication are distinct.
"""

import hashlib
import hmac
import json
import re
import time
from uuid import UUID

SIGNATURE_HEADER = "X-PulsePay-Signature"
TIMESTAMP_HEADER = "X-PulsePay-Timestamp"
EVENT_ID_HEADER = "X-PulsePay-Event-Id"


def build_signature(secret: str, timestamp: str, body: bytes | str) -> str:
    raw = body.encode("utf-8") if isinstance(body, str) else body
    return hmac.new(
        secret.encode("utf-8"), timestamp.encode("ascii") + b"." + raw, hashlib.sha256
    ).hexdigest()


def signature_header_value(secret: str, timestamp: str, body: bytes | str) -> str:
    return f"t={timestamp},v1={build_signature(secret, timestamp, body)}"


def verify_signature(
    secrets: list[str],
    header: str,
    body: bytes,
    event_id: str,
    *,
    now: int | None = None,
    tolerance: int = 300,
) -> bool:
    if (
        not secrets
        or len(secrets) > 2
        or not isinstance(body, bytes)
        or len(body) > 65536
        or len(header) > 256
        or not 1 <= tolerance <= 300
    ):
        return False
    fields = header.split(",")
    if len(fields) not in {2, 3} or re.fullmatch(r"t=[0-9]{1,12}", fields[0]) is None:
        return False
    timestamp = fields[0][2:]
    signatures = [
        field[3:] for field in fields[1:] if re.fullmatch(r"v1=[a-f0-9]{64}", field)
    ]
    if (
        len(signatures) != len(fields) - 1
        or abs((int(time.time()) if now is None else now) - int(timestamp)) > tolerance
    ):
        return False
    valid = False
    for key in secrets:
        expected = build_signature(key, timestamp, body)
        for signature in signatures:
            valid |= hmac.compare_digest(expected, signature)
    if not valid:
        return False
    try:
        payload = json.loads(body)
        return (
            str(UUID(event_id)) == event_id == payload["id"]
            and type(payload["version"]) is int
            and payload["version"] == 1
        )
    except (ValueError, KeyError, TypeError, UnicodeError):
        return False
