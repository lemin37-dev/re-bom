import argparse
import json
import os
from pathlib import Path

import psycopg

from rebom.ingestion.storage import make_store
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.serving.sync.shelter_detail import (
    load_shelter_sync_input,
    sync_shelter_details,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if os.environ.get("REBOM_S3_BUCKET") != "rebom-data-559987919299":
        raise RuntimeError("TEST_BUCKET_REQUIRED")

    if os.environ.get("REBOM_S3_PREFIX") != "bench_tmp/b-storage-test/shelter-detail":
        raise RuntimeError("TEST_PREFIX_REQUIRED")

    dsn = os.environ["REBOM_SHELTER_TEST_DSN"]
    params = psycopg.conninfo.conninfo_to_dict(dsn)

    if (
        params.get("host") != "127.0.0.1"
        or params.get("port") != "15439"
        or params.get("dbname") != "rebom"
        or params.get("hostaddr") not in (None, "127.0.0.1")
        or params.get("service")
    ):
        raise RuntimeError("LOCAL_TEST_DATABASE_REQUIRED")

    got = get_aws_catalog(profile=args.profile)
    catalog = got[0] if isinstance(got, tuple) else got
    store = make_store(Path("data"))

    rows, snapshot_id, run_id = load_shelter_sync_input(
        catalog, store
    )

    with psycopg.connect(dsn, autocommit=True) as conn:
        result = sync_shelter_details(
            conn,
            rows,
            snapshot_id,
            run_id,
            apply=args.apply,
        )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()