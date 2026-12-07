import gzip
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rebom.ingestion.shelter_api import collect_shelters
from rebom.ingestion.storage import make_store


KST = timezone(timedelta(hours=9))


def save_collection(store, rows, metadata, run_id, dt):
    prefix = f"bronze/shelter/raw/dt={dt}/run_id={run_id}"

    raw_key = f"{prefix}/shelters.jsonl.gz"
    manifest_key = f"{prefix}/manifest.json"

    if store.exists(raw_key) or store.exists(manifest_key):
        raise RuntimeError("RUN_ALREADY_EXISTS")

    raw = "".join(
        json.dumps(row, ensure_ascii=False) + "\n"
        for row in rows
    ).encode("utf-8")

    compressed = gzip.compress(raw, mtime=0)
    checksum = hashlib.sha256(compressed).hexdigest()

    manifest = {
        **metadata,
        "schema_version": 1,
        "source": "animalShelterSrvc_v2",
        "run_id": run_id,
        "dt": dt,
        "collected_at": datetime.now(KST).isoformat(),
        "raw_key": raw_key,
        "raw_sha256": checksum,
        "raw_size_bytes": len(compressed),
        "write_status": "COMMITTED",
        "allow_delete": False,
    }

    store.put_bytes(
        raw_key,
        compressed,
        overwrite=False,
    )

    store.put_bytes(
        manifest_key,
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8"),
        overwrite=False,
    )

    return manifest


def main():
    import os

    if os.environ.get("REBOM_S3_BUCKET") != "rebom-data-559987919299":
        raise RuntimeError("SHELTER_TEST_BUCKET_REQUIRED")

    if os.environ.get("REBOM_S3_PREFIX") != "bench_tmp/b-storage-test/shelter-detail":
        raise RuntimeError("SHELTER_TEST_PREFIX_REQUIRED")
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    rows, metadata = collect_shelters()

    if not args.apply:
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        return

    if not rows:
        raise RuntimeError("EMPTY_COLLECTION")

    now = datetime.now(KST)
    run_id = now.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]

    store = make_store(Path("data"))

    manifest = save_collection(
        store,
        rows,
        metadata,
        run_id,
        now.date().isoformat(),
    )

    xcom_dir = Path("/airflow/xcom")

    if xcom_dir.is_dir():
        output = {
            "run_id": manifest["run_id"],
            "dt": manifest["dt"],
            "manifest_key": (
                f"bronze/shelter/raw/dt={manifest['dt']}"
                f"/run_id={manifest['run_id']}/manifest.json"
            ),
        }

        (xcom_dir / "return.json").write_text(
            json.dumps(output),
            encoding="utf-8",
        )

    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
