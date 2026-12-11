import argparse
import json
import os
from pathlib import Path

import boto3
import psycopg

from rebom.ingestion.storage import S3Store
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.gold.shelter_environment import (
    get_shelter_gold_environment,
)
from rebom.serving.sync.shelter_gold import (
    load_gold_shelter_input,
    sync_gold_shelters,
)
from rebom.serving.sync import db

PROD_DB_SECRET_ID = "rebom/prod/rebom-db"


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--profile", default=None)
    parser.add_argument(
        "--environment",
        choices=["test", "prod"],
        default="test",
    )
    parser.add_argument("--expected-silver-run-id")
    parser.add_argument("--expected-silver-snapshot-id", type=int)
    parser.add_argument("--expected-gold-run-id")
    parser.add_argument("--expected-gold-snapshot-id", type=int)
    parser.add_argument("--xcom-output")
    parser.add_argument("--apply", action="store_true")

    args = parser.parse_args()
    environment = args.environment

    get_shelter_gold_environment(environment)

    if args.profile:
        os.environ["AWS_PROFILE"] = args.profile

    dsn = None

    if environment == "prod":
        if os.environ.get("REBOM_SHELTER_RDS_PROD_ENABLED") != "1":
            raise RuntimeError("SHELTER_RDS_PROD_DISABLED")

        # 운영 DB 시크릿을 명시해야 한다. 기본값 rebom/dev/rebom-db 는 개발 DB(rebom_dev)를 가리킨다
        # (docs/eks_migration_task_20261210.md T3a)
        if os.environ.get("REBOM_DB_SECRET_ID") != PROD_DB_SECRET_ID:
            raise RuntimeError("UNEXPECTED_DATABASE_SECRET")

        from rebom.common.migrate import db_params

        prod_params = db_params()

        allowed_host = (
            "rebom-dev-pg.c96qgackku5d.ap-northeast-2.rds.amazonaws.com"
        )

        host = prod_params["host"]
        port = prod_params["port"]

        if (host, port) not in (
            ("127.0.0.1", 15432),
            (allowed_host, 5432),
        ):
            raise RuntimeError("UNEXPECTED_PROD_DATABASE_TARGET")

        if prod_params["dbname"] != "rebom":
            raise RuntimeError("UNEXPECTED_PROD_DATABASE_NAME")

    else:
        dsn = os.environ["REBOM_SHELTER_TEST_DSN"]
        params = psycopg.conninfo.conninfo_to_dict(dsn)

        if (
            params.get("host") != "127.0.0.1"
            or params.get("port") != "15439"
            or params.get("dbname") != "rebom_shelter_gold_test"
            or params.get("hostaddr") not in (None, "127.0.0.1")
            or params.get("service")
        ):
            raise RuntimeError("LOCAL_TEST_DATABASE_REQUIRED")

    session = boto3.Session(profile_name=args.profile)

    store = S3Store(
        session.client("s3"),
        "rebom-data-559987919299",
    )

    catalog = get_aws_catalog(profile=args.profile)

    rows, state = load_gold_shelter_input(
        catalog, store, environment
    )

    expected = {
        "silver_run_id": args.expected_silver_run_id,
        "silver_snapshot_id": args.expected_silver_snapshot_id,
        "gold_run_id": args.expected_gold_run_id,
        "gold_snapshot_id": args.expected_gold_snapshot_id,
    }

    for key, value in expected.items():
        if value is not None and state.get(key) != value:
            raise RuntimeError(
                f"EXPECTED_{key.upper()}_MISMATCH"
            )

    connection = (
        psycopg.connect(dsn, autocommit=True)
        if environment == "test"
        else psycopg.connect(**prod_params, autocommit=True)
    )

    with connection as conn:
        expected_database = (
            "rebom_shelter_gold_test"
            if environment == "test"
            else "rebom"
        )

        actual_database = conn.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if actual_database != expected_database:
            raise RuntimeError("CONNECTED_DATABASE_MISMATCH")

        result = sync_gold_shelters(
            conn,
            rows,
            state,
            apply=args.apply,
        )

    result["environment"] = environment

    if args.xcom_output:
        target = Path(args.xcom_output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(result, default=str),
            encoding="utf-8",
        )

    print(json.dumps(result, indent=2, default=str))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
