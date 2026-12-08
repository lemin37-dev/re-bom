"""Signed shelter recovery evidence verification."""

import base64
import binascii
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PublicKey,
)


SCHEMA_VERSION = 1
PURPOSE = "rebom-shelter-coordinate-recovery"


def canonical_payload(payload):
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def verify_signed_evidence(envelope, public_key, environment):
    if environment not in ("test", "prod"):
        raise ValueError("INVALID_ENVIRONMENT")

    if not isinstance(envelope, dict):
        raise ValueError("INVALID_SIGNED_ENVELOPE")

    if set(envelope) != {"payload", "signature"}:
        raise ValueError("INVALID_ENVELOPE_FIELDS")

    payload = envelope["payload"]

    if not isinstance(payload, dict):
        raise ValueError("INVALID_PAYLOAD")

    try:
        signature = base64.b64decode(
            envelope["signature"], validate=True
        )

        Ed25519PublicKey.from_public_bytes(
            public_key
        ).verify(
            signature,
            canonical_payload(payload),
        )

    except (
        InvalidSignature,
        ValueError,
        TypeError,
        binascii.Error,
    ):
        raise ValueError("INVALID_SIGNATURE") from None

    if type(payload.get("schema_version")) is not int:
        raise ValueError("INVALID_SCHEMA_VERSION")

    if payload["schema_version"] != SCHEMA_VERSION:
        raise ValueError("INVALID_SCHEMA_VERSION")

    if payload.get("purpose") != PURPOSE:
        raise ValueError("INVALID_PURPOSE")

    if payload.get("environment") != environment:
        raise ValueError("EVIDENCE_ENVIRONMENT_MISMATCH")

    evidence = payload.get("evidence")

    if not isinstance(evidence, dict):
        raise ValueError("INVALID_EVIDENCE")

    for key, record in evidence.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("INVALID_EVIDENCE_KEY")

        if not isinstance(record, dict):
            raise ValueError("INVALID_EVIDENCE_RECORD")

        approver = record.get("approved_by", "")

        if (
            isinstance(approver, str)
            and approver.strip().upper()
            == "DRY_RUN_SIMULATION_ONLY"
        ):
            raise ValueError("SIMULATION_EVIDENCE_FORBIDDEN")

    return evidence
