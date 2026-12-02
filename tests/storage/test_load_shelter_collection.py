import json

import pytest

from rebom.ingestion.storage import LocalStore
from rebom.ingestion.shelter_collect import save_collection
from rebom.storage.silver.load_shelter_collection import (
    load_shelter_collection,
    prepare_shelter_details,
)


@pytest.fixture
def collection(tmp_path):
    store = LocalStore(tmp_path)

    rows = [{
        "careRegNo": "001",
        "careNm": "보호소A",
        "careAddr": "서울특별시 강동구",
        "lat": 37.5,
        "lng": 127.1,
    }]

    metadata = {
        "received_count": 1,
        "reported_total": 868,
        "collection_status": "PARTIAL",
    }

    manifest = save_collection(
        store, rows, metadata, "test-001", "2026-12-02"
    )

    key = "bronze/shelter/raw/dt=2026-12-02/run_id=test-001/manifest.json"

    return store, key, manifest, rows


def test_load_collection(collection):
    store, key, manifest, rows = collection

    loaded, saved = load_shelter_collection(store, key)

    assert loaded == rows
    assert saved == manifest


def test_end_to_end(collection):
    store, key, _, _ = collection

    existing = [
        {
            "care_reg_no": "001",
            "care_name": "보호소A",
            "care_address": "서울특별시 강동구",
        },
        {
            "care_reg_no": "002",
            "care_name": "보호소B",
        },
    ]

    result = prepare_shelter_details(store, key, existing)

    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["output_count"] == 2
    assert result["summary"]["deleted_count"] == 0
    assert result["merged"][0]["latitude"] == 37.5
    assert result["merged"][1]["detail_status"] == "unmatched"
    assert result["collection_status"] == "PARTIAL"


def test_missing_manifest(collection):
    store, _, _, _ = collection

    with pytest.raises(RuntimeError, match="MANIFEST_NOT_FOUND"):
        load_shelter_collection(store, "missing.json")


@pytest.mark.parametrize("field,value,error", [
    ("write_status", "FAILED", "COLLECTION_NOT_COMMITTED"),
    ("schema_version", 99, "UNSUPPORTED_SCHEMA_VERSION"),
    ("source", "unknown", "INVALID_SOURCE"),
    ("raw_key", "wrong.json", "RAW_PATH_MISMATCH"),
    ("raw_sha256", "wrong", "RAW_CHECKSUM_MISMATCH"),
    ("raw_size_bytes", 0, "RAW_SIZE_MISMATCH"),
    ("received_count", 99, "RAW_COUNT_MISMATCH"),
])
def test_invalid_manifest(collection, field, value, error):
    store, key, manifest, _ = collection

    manifest[field] = value
    store.put_bytes(key, json.dumps(manifest).encode("utf-8"))

    with pytest.raises(RuntimeError, match=error):
        load_shelter_collection(store, key)


def test_missing_raw(collection):
    store, key, manifest, _ = collection

    (store.root / manifest["raw_key"]).unlink()

    with pytest.raises(RuntimeError, match="RAW_NOT_FOUND"):
        load_shelter_collection(store, key)
