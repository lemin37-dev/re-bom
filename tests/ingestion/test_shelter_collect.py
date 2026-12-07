import gzip
import hashlib
import json

import pytest

from rebom.ingestion.shelter_collect import save_collection
from rebom.ingestion.storage import LocalStore


ROWS = [
    {"careRegNo": "001", "careNm": "보호소A"},
    {"careRegNo": "002", "careNm": "보호소B"},
]

METADATA = {
    "reported_total": 868,
    "received_count": 2,
    "collection_status": "PARTIAL",
    "allow_delete": False,
}

RUN_ID = "test-run-001"
DT = "2026-12-02"


def test_raw_and_manifest_saved(tmp_path):
    store = LocalStore(tmp_path)

    manifest = save_collection(
        store, ROWS, METADATA, RUN_ID, DT
    )

    raw = store.get_bytes(manifest["raw_key"])

    restored = [
        json.loads(line)
        for line in gzip.decompress(raw).decode("utf-8").splitlines()
    ]

    assert restored == ROWS
    assert manifest["write_status"] == "COMMITTED"

    manifest_key = (
        f"bronze/shelter/raw/dt={DT}/run_id={RUN_ID}/manifest.json"
    )

    saved = json.loads(store.get_bytes(manifest_key))
    assert saved == manifest


def test_checksum(tmp_path):
    store = LocalStore(tmp_path)

    manifest = save_collection(
        store, ROWS, METADATA, RUN_ID, DT
    )

    raw = store.get_bytes(manifest["raw_key"])

    assert hashlib.sha256(raw).hexdigest() == manifest["raw_sha256"]
    assert len(raw) == manifest["raw_size_bytes"]


def test_duplicate_run_blocked(tmp_path):
    store = LocalStore(tmp_path)

    save_collection(store, ROWS, METADATA, RUN_ID, DT)

    with pytest.raises(RuntimeError, match="RUN_ALREADY_EXISTS"):
        save_collection(store, ROWS, METADATA, RUN_ID, DT)


def test_partial_metadata_preserved(tmp_path):
    manifest = save_collection(
        LocalStore(tmp_path), ROWS, METADATA, RUN_ID, DT
    )

    assert manifest["reported_total"] == 868
    assert manifest["received_count"] == 2
    assert manifest["collection_status"] == "PARTIAL"
    assert manifest["allow_delete"] is False


def test_raw_failure_does_not_publish_manifest(tmp_path):
    class FailingStore(LocalStore):
        def put_bytes(self, key, data, overwrite=True):
            if key.endswith(".jsonl.gz"):
                raise RuntimeError("UPLOAD_FAILED")

            super().put_bytes(key, data, overwrite)

    store = FailingStore(tmp_path)

    with pytest.raises(RuntimeError, match="UPLOAD_FAILED"):
        save_collection(store, ROWS, METADATA, RUN_ID, DT)

    assert not list(tmp_path.rglob("manifest.json"))
