import gzip
import hashlib
import json

from rebom.storage.silver.merge_shelter_details import (
    merge_shelter_details,
)


def load_shelter_collection(store, manifest_key):
    manifest_bytes = store.get_bytes(manifest_key)

    if manifest_bytes is None:
        raise RuntimeError("MANIFEST_NOT_FOUND")

    manifest = json.loads(manifest_bytes)

    if manifest.get("schema_version") != 1:
        raise RuntimeError("UNSUPPORTED_SCHEMA_VERSION")

    if manifest.get("write_status") != "COMMITTED":
        raise RuntimeError("COLLECTION_NOT_COMMITTED")

    if manifest.get("source") != "animalShelterSrvc_v2":
        raise RuntimeError("INVALID_SOURCE")

    if manifest.get("collection_status") not in ("COMPLETE", "PARTIAL"):
        raise RuntimeError("INVALID_COLLECTION_STATUS")

    prefix = (
        f"bronze/shelter/raw/dt={manifest['dt']}"
        f"/run_id={manifest['run_id']}"
    )

    expected_manifest = f"{prefix}/manifest.json"
    expected_raw = f"{prefix}/shelters.jsonl.gz"

    if manifest_key != expected_manifest:
        raise RuntimeError("MANIFEST_PATH_MISMATCH")

    if manifest.get("raw_key") != expected_raw:
        raise RuntimeError("RAW_PATH_MISMATCH")

    raw = store.get_bytes(expected_raw)

    if raw is None:
        raise RuntimeError("RAW_NOT_FOUND")

    if len(raw) != manifest["raw_size_bytes"]:
        raise RuntimeError("RAW_SIZE_MISMATCH")

    if hashlib.sha256(raw).hexdigest() != manifest["raw_sha256"]:
        raise RuntimeError("RAW_CHECKSUM_MISMATCH")

    rows = [
        json.loads(line)
        for line in gzip.decompress(raw).decode("utf-8").splitlines()
    ]

    if not rows:
        raise RuntimeError("EMPTY_COLLECTION")

    if any(not isinstance(row, dict) for row in rows):
        raise RuntimeError("INVALID_RAW_ROW")

    if len(rows) != manifest["received_count"]:
        raise RuntimeError("RAW_COUNT_MISMATCH")

    return rows, manifest


def prepare_shelter_details(store, manifest_key, existing_rows):
    rows, manifest = load_shelter_collection(
        store,
        manifest_key,
    )

    result = merge_shelter_details(existing_rows, rows)

    result["source_run_id"] = manifest["run_id"]
    result["collection_status"] = manifest["collection_status"]

    return result
