"""Load and verify explicitly pinned recovery evidence."""

import base64
import hashlib
import hmac
import json
import re

from rebom.storage.silver.shelter_recovery_signature import (
    verify_signed_evidence,
)


RECOVERY_KEYS = {
    "test": "state/shelter_recovery/approved.json",
    "prod": "silver/rescue/recovery/shelter/approved.json",
}

MAX_EVIDENCE_BYTES = 1024 * 1024


def load_pinned_recovery_evidence(
    store,
    environment,
    expected_sha256,
    public_key,
):
    if environment not in RECOVERY_KEYS:
        raise ValueError("INVALID_ENVIRONMENT")

    if not isinstance(expected_sha256, str) or not re.fullmatch(
        r"[a-fA-F0-9]{64}", expected_sha256
    ):
        raise ValueError("INVALID_EXPECTED_SHA256")

    if not public_key:
        raise ValueError("RECOVERY_PUBLIC_KEY_MISSING")

    key = base64.b64decode(public_key, validate=True)

    if len(key) != 32:
        raise ValueError("INVALID_RECOVERY_PUBLIC_KEY")

    raw = store.get_bytes(RECOVERY_KEYS[environment])

    if raw is None:
        raise ValueError("RECOVERY_EVIDENCE_MISSING")

    if len(raw) > MAX_EVIDENCE_BYTES:
        raise ValueError("RECOVERY_EVIDENCE_TOO_LARGE")

    actual = hashlib.sha256(raw).hexdigest()

    if not hmac.compare_digest(
        actual, expected_sha256.lower()
    ):
        raise ValueError("RECOVERY_EVIDENCE_HASH_MISMATCH")

    envelope = json.loads(raw.decode("utf-8"))

    evidence = verify_signed_evidence(
        envelope, key, environment
    )

    for record in evidence.values():
        if record.get("reference_source") != "public_data":
            raise ValueError("UNSUPPORTED_REFERENCE_SOURCE")

        if not record.get("reference_dataset_id"):
            raise ValueError("REFERENCE_DATASET_MISSING")

        checksum = record.get("reference_file_sha256", "")

        if not isinstance(checksum, str) or not re.fullmatch(
            r"[a-fA-F0-9]{64}", checksum
        ):
            raise ValueError("INVALID_REFERENCE_FILE_HASH")

    return evidence
