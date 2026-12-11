import io
import json
import runpy
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from botocore.exceptions import ClientError


ROOT = Path(__file__).resolve().parents[2]

MIGRATION = runpy.run_path(str(
    ROOT / "scripts/storage/rebom_migrate_prod_silver.py"
))

CREATOR = runpy.run_path(str(
    ROOT / "scripts/storage/rebom_create_prod_silver_tables.py"
))

BUCKET = MIGRATION["MIGRATION_BUCKET"]
LOCK_KEY = MIGRATION["MIGRATION_LOCK_KEY"]


@pytest.fixture
def s3():
    client = Mock()
    client.put_object.return_value = {"ETag": '"test-etag"'}
    return client


@pytest.fixture
def record():
    return {
        "migration_id": "migration-test",
        "source_environment": "test",
        "target_environment": "prod",
        "table_count": 5,
        "total_row_count": 500,
        "status": "MIGRATION_VERIFIED",
        "activation_status": "BLOCKED",
    }


def test_lock_acquire_and_conditional_release(s3):
    with MIGRATION["migration_lock"](s3, BUCKET, "test-run"):
        assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
        s3.delete_object.assert_not_called()

    s3.delete_object.assert_called_once_with(
        Bucket=BUCKET,
        Key=LOCK_KEY,
        IfMatch='"test-etag"',
    )


@pytest.mark.parametrize("code", ["409", "412"])
def test_concurrent_migration_blocked(s3, code):
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": code}}, "PutObject"
    )

    with pytest.raises(RuntimeError, match="PROD_MIGRATION_LOCKED"):
        with MIGRATION["migration_lock"](s3, BUCKET, "test-run"):
            pytest.fail("LOCK_BYPASSED")

    s3.delete_object.assert_not_called()


def test_lock_released_after_failure(s3):
    with pytest.raises(ValueError, match="SIMULATED_FAILURE"):
        with MIGRATION["migration_lock"](s3, BUCKET, "test-run"):
            raise ValueError("SIMULATED_FAILURE")

    s3.delete_object.assert_called_once()


def test_wrong_bucket_blocked(s3):
    with pytest.raises(RuntimeError, match="MIGRATION_BUCKET_MISMATCH"):
        with MIGRATION["migration_lock"](s3, "wrong-bucket", "test-run"):
            pytest.fail("WRONG_BUCKET_ALLOWED")

    s3.put_object.assert_not_called()


def test_empty_target_storage_allowed(s3):
    catalog = Mock()
    catalog.table_exists.return_value = False
    s3.list_objects_v2.return_value = {"KeyCount": 0}

    assert MIGRATION["validate_target_storage"](
        s3, catalog, CREATOR["build_plan"]()
    )

    assert s3.list_objects_v2.call_count == 5


def test_orphan_files_blocked(s3):
    catalog = Mock()
    catalog.table_exists.return_value = False

    s3.list_objects_v2.return_value = {
        "KeyCount": 1,
        "Contents": [{"Key": "orphan.metadata.json"}],
    }

    with pytest.raises(RuntimeError, match="TARGET_STORAGE_NOT_EMPTY"):
        MIGRATION["validate_target_storage"](
            s3, catalog, CREATOR["build_plan"]()
        )


def test_wrong_existing_location_blocked(s3):
    catalog = Mock()
    catalog.table_exists.return_value = True
    catalog.load_table.return_value.location.return_value = "s3://wrong/path"

    with pytest.raises(RuntimeError, match="TARGET_LOCATION_MISMATCH"):
        MIGRATION["validate_target_storage"](
            s3, catalog, CREATOR["build_plan"]()
        )


def test_test_storage_target_blocked(s3):
    plan = CREATOR["build_plan"]()
    plan[0]["target_location"] = plan[0]["source_location"]

    with pytest.raises(
        RuntimeError, match="INVALID_MIGRATION_TARGET_LOCATION"
    ):
        MIGRATION["validate_target_storage"](s3, Mock(), plan)


def test_completion_record_created(s3, record):
    assert MIGRATION["save_migration_record"](
        s3, BUCKET, record
    ) == "CREATED"

    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"


def test_identical_completion_record_reused(s3, record):
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": "412"}}, "PutObject"
    )

    s3.get_object.return_value = {
        "Body": io.BytesIO(json.dumps(record).encode())
    }

    assert MIGRATION["save_migration_record"](
        s3, BUCKET, record
    ) == "REUSED"


def test_completion_record_overwrite_blocked(s3, record):
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": "412"}}, "PutObject"
    )

    s3.get_object.return_value = {
        "Body": io.BytesIO(json.dumps(record).encode())
    }

    changed = deepcopy(record)
    changed["total_row_count"] = 999

    with pytest.raises(RuntimeError, match="MIGRATION_RECORD_CONFLICT"):
        MIGRATION["save_migration_record"](s3, BUCKET, changed)


def test_unapproved_activation_blocked(s3, record):
    record["activation_status"] = "ACTIVE"

    with pytest.raises(RuntimeError, match="INVALID_MIGRATION_RECORD"):
        MIGRATION["save_migration_record"](s3, BUCKET, record)

    s3.put_object.assert_not_called()


def test_invalid_baseline_blocks_migration_and_record(s3):
    execute = MIGRATION["execute_migration"]
    migrate = Mock()
    save = Mock()

    with patch.dict(execute.__globals__, {
        "load_migration_plan": Mock(return_value=[]),
        "validate_saved_plan": Mock(),
        "validate_target_storage": Mock(),
        "build_cutover_baseline": Mock(
            side_effect=RuntimeError("INVALID_BASELINE")
        ),
        "migrate_all_tables": migrate,
        "save_migration_record": save,
    }):
        with pytest.raises(RuntimeError, match="INVALID_BASELINE"):
            execute(
                s3, Mock(), "plan.json",
                "migration-test", Mock(), [],
                baseline_evidence={},
            )

    migrate.assert_not_called()
    save.assert_not_called()
    s3.delete_object.assert_called_once()
