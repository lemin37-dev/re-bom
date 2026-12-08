import base64
import copy

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from rebom.storage.silver.shelter_recovery_signature import (
    canonical_payload,
    verify_signed_evidence,
    PURPOSE,
)


def signed(environment="test", changes=None):
    key = Ed25519PrivateKey.generate()

    payload = {
        "schema_version": 1,
        "purpose": PURPOSE,
        "environment": environment,
        "evidence": {
            "001": {
                "approved": True,
                "approved_by": "test-approver",
            }
        },
    }

    if changes:
        payload.update(changes)

    envelope = {
        "payload": payload,
        "signature": base64.b64encode(
            key.sign(canonical_payload(payload))
        ).decode("ascii"),
    }

    return envelope, key.public_key().public_bytes_raw()


def test_valid_signature():
    envelope, public = signed()

    result = verify_signed_evidence(
        envelope, public, "test"
    )

    assert result == envelope["payload"]["evidence"]


def test_tampered_record():
    envelope, public = signed()

    envelope["payload"]["evidence"]["001"][
        "approved_by"
    ] = "changed"

    with pytest.raises(ValueError, match="INVALID_SIGNATURE"):
        verify_signed_evidence(
            envelope, public, "test"
        )


def test_wrong_signing_key():
    envelope, _ = signed()
    _, public = signed()

    with pytest.raises(ValueError, match="INVALID_SIGNATURE"):
        verify_signed_evidence(
            envelope, public, "test"
        )


def test_cross_environment_rejected():
    envelope, public = signed("test")

    with pytest.raises(
        ValueError,
        match="EVIDENCE_ENVIRONMENT_MISMATCH",
    ):
        verify_signed_evidence(
            envelope, public, "prod"
        )


def test_invalid_purpose():
    envelope, public = signed(
        changes={"purpose": "another-purpose"}
    )

    with pytest.raises(ValueError, match="INVALID_PURPOSE"):
        verify_signed_evidence(
            envelope, public, "test"
        )


@pytest.mark.parametrize("version", [0, 2, True, "1"])
def test_invalid_schema_version(version):
    envelope, public = signed(
        changes={"schema_version": version}
    )

    with pytest.raises(
        ValueError, match="INVALID_SCHEMA_VERSION"
    ):
        verify_signed_evidence(
            envelope, public, "test"
        )


def test_invalid_signature_encoding():
    envelope, public = signed()
    envelope["signature"] = "!!!"

    with pytest.raises(ValueError, match="INVALID_SIGNATURE"):
        verify_signed_evidence(
            envelope, public, "test"
        )


def test_simulation_evidence_rejected():
    envelope, public = signed(changes={
        "evidence": {
            "001": {
                "approved": True,
                "approved_by": "DRY_RUN_SIMULATION_ONLY",
            }
        }
    })

    with pytest.raises(
        ValueError,
        match="SIMULATION_EVIDENCE_FORBIDDEN",
    ):
        verify_signed_evidence(
            envelope, public, "test"
        )


@pytest.mark.parametrize("evidence", [
    [],
    None,
    {"": {}},
    {"001": []},
])
def test_invalid_evidence(evidence):
    envelope, public = signed(
        changes={"evidence": evidence}
    )

    with pytest.raises(ValueError, match="INVALID_EVIDENCE"):
        verify_signed_evidence(
            envelope, public, "test"
        )
