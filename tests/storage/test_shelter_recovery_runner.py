import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts/storage/rebom_run_shelter_detail_test.py"
)

load_evidence = runpy.run_path(
    str(SCRIPT)
)["load_recovery_evidence"]


def test_no_evidence():
    assert load_evidence(None) == {}


def test_valid_evidence_file(tmp_path):
    path = tmp_path / "evidence.json"

    expected = {
        "001": {"approved": False}
    }

    path.write_text(
        json.dumps(expected),
        encoding="utf-8",
    )

    assert load_evidence(path) == expected


@pytest.mark.parametrize("value", [
    [],
    None,
    "invalid",
    {"": {}},
    {"001": []},
    {"001": None},
])
def test_invalid_evidence_structure(tmp_path, value):
    path = tmp_path / "invalid.json"

    path.write_text(
        json.dumps(value),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_evidence(path)


def test_malformed_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{broken", encoding="utf-8")

    with pytest.raises(ValueError):
        load_evidence(path)


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_evidence(tmp_path / "missing.json")


@pytest.mark.parametrize("environment", ["test", "prod"])
def test_recovery_apply_blocked(environment):
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--manifest-key", "unused",
            "--environment", environment,
            "--recovery-evidence", "unused.json",
            "--apply",
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert (
        "Recovery evidence is currently dry-run only"
        in result.stderr
    )


def make_signed_file(tmp_path, environment="test"):
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from rebom.storage.silver.shelter_recovery_signature import (
        canonical_payload,
        PURPOSE,
    )

    private = Ed25519PrivateKey.generate()

    payload = {
        "schema_version": 1,
        "purpose": PURPOSE,
        "environment": environment,
        "evidence": {
            "001": {
                "approved": True,
                "approved_by": "test-approver",
            },
        },
    }

    envelope = {
        "payload": payload,
        "signature": base64.b64encode(
            private.sign(canonical_payload(payload))
        ).decode("ascii"),
    }

    path = tmp_path / "signed.json"

    path.write_text(
        json.dumps(envelope),
        encoding="utf-8",
    )

    public = base64.b64encode(
        private.public_key().public_bytes_raw()
    ).decode("ascii")

    return path, public, payload["evidence"]


def load_signed(path, environment, public):
    loader = runpy.run_path(
        str(SCRIPT)
    )["load_signed_recovery_evidence"]

    return loader(path, environment, public)


def test_signed_runner_valid(tmp_path):
    path, public, expected = make_signed_file(tmp_path)

    assert load_signed(
        path, "test", public
    ) == expected


def test_signed_runner_missing_key(tmp_path):
    path, _, _ = make_signed_file(tmp_path)

    with pytest.raises(
        ValueError,
        match="RECOVERY_PUBLIC_KEY_MISSING",
    ):
        load_signed(path, "test", None)


def test_signed_runner_wrong_environment(tmp_path):
    path, public, _ = make_signed_file(tmp_path)

    with pytest.raises(
        ValueError,
        match="EVIDENCE_ENVIRONMENT_MISMATCH",
    ):
        load_signed(path, "prod", public)


def test_signed_runner_tampered(tmp_path):
    path, public, _ = make_signed_file(tmp_path)

    envelope = json.loads(path.read_text(encoding="utf-8"))

    envelope["payload"]["evidence"]["001"][
        "approved_by"
    ] = "tampered"

    path.write_text(
        json.dumps(envelope),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="INVALID_SIGNATURE",
    ):
        load_signed(path, "test", public)


@pytest.mark.parametrize("environment", ["test", "prod"])
def test_signed_runner_apply_blocked(environment):
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--manifest-key", "unused",
            "--environment", environment,
            "--signed-recovery-evidence", "unused.json",
            "--apply",
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert (
        "Signed recovery evidence is currently dry-run only"
        in result.stderr
    )


def test_conflicting_evidence_sources():
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--manifest-key", "unused",
            "--recovery-evidence", "plain.json",
            "--signed-recovery-evidence", "signed.json",
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "RECOVERY_EVIDENCE_SOURCE_CONFLICT" in result.stderr
