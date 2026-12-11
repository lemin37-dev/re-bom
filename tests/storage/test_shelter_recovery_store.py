import base64
import hashlib
import json

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from rebom.storage.silver.shelter_recovery_signature import (
    PURPOSE,
    canonical_payload,
)

from rebom.storage.silver.shelter_recovery_store import (
    RECOVERY_KEYS,
    load_pinned_recovery_evidence,
)


class FakeStore:
    def __init__(self, raw):
        self.raw = raw
        self.read_keys = []

    def get_bytes(self, key):
        self.read_keys.append(key)
        return self.raw


def make_signed(
    environment="test",
    source="public_data",
    changes=None,
):
    private = Ed25519PrivateKey.generate()

    record = {
        "reference_source": source,
        "reference_dataset_id": "15032300",
        "reference_file_sha256": "a" * 64,
        "approved": True,
        "approved_by": "test-approver",
    }

    if changes:
        record.update(changes)

    payload = {
        "schema_version": 1,
        "purpose": PURPOSE,
        "environment": environment,
        "evidence": {"001": record},
    }

    envelope = {
        "payload": payload,
        "signature": base64.b64encode(
            private.sign(canonical_payload(payload))
        ).decode("ascii"),
    }

    raw = canonical_payload(envelope)

    public = base64.b64encode(
        private.public_key().public_bytes_raw()
    ).decode("ascii")

    return (
        raw,
        hashlib.sha256(raw).hexdigest(),
        public,
        payload["evidence"],
    )


def test_valid_pinned_evidence():
    raw, checksum, public, expected = make_signed()

    store = FakeStore(raw)

    assert load_pinned_recovery_evidence(
        store, "test", checksum, public
    ) == expected

    assert store.read_keys == [
        RECOVERY_KEYS["test"]
    ]


def test_missing_evidence():
    _, checksum, public, _ = make_signed()

    with pytest.raises(
        ValueError, match="RECOVERY_EVIDENCE_MISSING"
    ):
        load_pinned_recovery_evidence(
            FakeStore(None), "test", checksum, public
        )


def test_old_signed_file_rejected():
    raw, _, public, _ = make_signed()

    with pytest.raises(
        ValueError,
        match="RECOVERY_EVIDENCE_HASH_MISMATCH",
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", "b" * 64, public
        )


def test_tampered_file():
    raw, checksum, public, _ = make_signed()

    with pytest.raises(
        ValueError,
        match="RECOVERY_EVIDENCE_HASH_MISMATCH",
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw + b" "),
            "test", checksum, public,
        )


def test_wrong_key():
    raw, checksum, _, _ = make_signed()
    _, _, public, _ = make_signed()

    with pytest.raises(
        ValueError, match="INVALID_SIGNATURE"
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", checksum, public
        )


def test_wrong_environment():
    raw, checksum, public, _ = make_signed()

    with pytest.raises(
        ValueError,
        match="EVIDENCE_ENVIRONMENT_MISMATCH",
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "prod", checksum, public
        )


def test_kakao_reference_rejected():
    raw, checksum, public, _ = make_signed(
        source="kakao"
    )

    with pytest.raises(
        ValueError,
        match="UNSUPPORTED_REFERENCE_SOURCE",
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", checksum, public
        )


@pytest.mark.parametrize("changes,error", [
    (
        {"reference_dataset_id": ""},
        "REFERENCE_DATASET_MISSING",
    ),
    (
        {"reference_file_sha256": "invalid"},
        "INVALID_REFERENCE_FILE_HASH",
    ),
])
def test_invalid_reference_metadata(changes, error):
    raw, checksum, public, _ = make_signed(
        changes=changes
    )

    with pytest.raises(ValueError, match=error):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", checksum, public
        )


def test_missing_trust_configuration():
    raw, checksum, public, _ = make_signed()

    with pytest.raises(
        ValueError, match="INVALID_EXPECTED_SHA256"
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", "", public
        )

    with pytest.raises(
        ValueError, match="RECOVERY_PUBLIC_KEY_MISSING"
    ):
        load_pinned_recovery_evidence(
            FakeStore(raw), "test", checksum, ""
        )


def resolve(store, environment, local, environ):
    import runpy
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[2]
        / "scripts/storage/rebom_run_shelter_detail_test.py"
    )

    runner = runpy.run_path(str(script))

    return runner["resolve_recovery_evidence"](
        store, environment, local, environ
    )


def test_activation_disabled_by_default():
    store = FakeStore(None)

    assert resolve(store, "prod", {}, {}) == {}
    assert store.read_keys == []


def test_activation_preserves_local_dry_run():
    store = FakeStore(None)
    evidence = {"001": {"approved": False}}

    assert resolve(store, "test", evidence, {}) == evidence
    assert store.read_keys == []


def test_activation_enabled():
    raw, checksum, public, expected = make_signed("prod")

    store = FakeStore(raw)

    environ = {
        "REBOM_SHELTER_RECOVERY_ENABLED": "1",
        "REBOM_SHELTER_RECOVERY_SHA256": checksum,
        "REBOM_SHELTER_RECOVERY_PUBLIC_KEY": public,
    }

    assert resolve(
        store, "prod", {}, environ
    ) == expected

    assert store.read_keys == [
        RECOVERY_KEYS["prod"]
    ]


def test_activation_missing_configuration():
    store = FakeStore(None)

    with pytest.raises(
        ValueError, match="INVALID_EXPECTED_SHA256"
    ):
        resolve(
            store,
            "prod",
            {},
            {"REBOM_SHELTER_RECOVERY_ENABLED": "1"},
        )


def test_activation_conflicting_sources():
    with pytest.raises(
        ValueError,
        match="RECOVERY_EVIDENCE_SOURCE_CONFLICT",
    ):
        resolve(
            FakeStore(None),
            "prod",
            {"001": {}},
            {"REBOM_SHELTER_RECOVERY_ENABLED": "1"},
        )


def test_activation_invalid_switch():
    with pytest.raises(
        ValueError, match="INVALID_RECOVERY_ENABLED"
    ):
        resolve(
            FakeStore(None),
            "prod",
            {},
            {"REBOM_SHELTER_RECOVERY_ENABLED": "invalid"},
        )


def test_activation_rejects_old_evidence():
    raw, checksum, public, _ = make_signed("prod")

    with pytest.raises(
        ValueError,
        match="RECOVERY_EVIDENCE_HASH_MISMATCH",
    ):
        resolve(
            FakeStore(raw),
            "prod",
            {},
            {
                "REBOM_SHELTER_RECOVERY_ENABLED": "1",
                "REBOM_SHELTER_RECOVERY_SHA256": "b" * 64,
                "REBOM_SHELTER_RECOVERY_PUBLIC_KEY": public,
            },
        )
