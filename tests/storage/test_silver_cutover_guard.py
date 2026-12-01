import io
import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock

import pytest

from rebom.storage.silver.environment_config import (
    TEST,
    PROD,
    get_silver_environment,
)

from rebom.storage.silver.cutover_guard import (
    ensure_after_cutover,
    load_cutover_baseline,
    validate_cutover_run,
)


BUCKET = "rebom-data-559987919299"
KEY = "silver/rescue/migration/migration-test/completed.json"
RUN_ID = "20261201T030013-a7fbd2"
NEW_RUN_ID = "20261202T030013-a7fbd2"


@pytest.fixture
def baseline():
    return {
        "bronze_run_id": RUN_ID,
        "notice_run_id": RUN_ID,
        "photo_run_id": "20261201T030653-96ce32",
        "shelter_run_id": RUN_ID,
        "previous_publish_seq": 8,
        "status": "BASELINE_CANDIDATE",
        "activation_status": "BLOCKED",
    }


@pytest.fixture
def record(baseline):
    return {
        "migration_id": "migration-test",
        "source_environment": "test",
        "target_environment": "prod",
        "table_count": 5,
        "status": "MIGRATION_VERIFIED",
        "activation_status": "BLOCKED",
        "cutover_baseline": baseline,
    }


def make_s3(record):
    s3 = Mock()

    s3.get_object.side_effect = lambda **kwargs: {
        "Body": io.BytesIO(json.dumps(record).encode("utf-8"))
    }

    return s3


@pytest.mark.parametrize("run_id,error", [
    ("20261130T030013-a7fbd2", "STALE_CUTOVER_RUN"),
    (RUN_ID, "ALREADY_MIGRATED_RUN"),
    ("20261201T030013-ffffff", "CUTOVER_RUN_TIME_CONFLICT"),
])
def test_old_run_blocked(run_id, error):
    with pytest.raises(RuntimeError, match=error):
        ensure_after_cutover(run_id, RUN_ID)


def test_new_run_allowed():
    assert ensure_after_cutover(
        NEW_RUN_ID, RUN_ID
    ) == "ALLOWED"


@pytest.mark.parametrize("run_id", [
    None, "", "invalid", "20261301T030013-a7fbd2"
])
def test_invalid_run_id_blocked(run_id):
    with pytest.raises(ValueError):
        ensure_after_cutover(run_id, RUN_ID)


def test_baseline_loaded(record, baseline):
    s3 = make_s3(record)

    assert load_cutover_baseline(
        s3, BUCKET, KEY
    ) == baseline

    s3.get_object.assert_called_once_with(
        Bucket=BUCKET, Key=KEY
    )


@pytest.mark.parametrize("field,value", [
    ("migration_id", "wrong"),
    ("status", "PENDING"),
    ("target_environment", "test"),
    ("table_count", 4),
    ("activation_status", "ACTIVE"),
    ("cutover_baseline", None),
])
def test_invalid_record_blocked(record, field, value):
    invalid = deepcopy(record)
    invalid[field] = value

    with pytest.raises(RuntimeError):
        load_cutover_baseline(
            make_s3(invalid), BUCKET, KEY
        )


@pytest.mark.parametrize("key", [
    "", "bench_tmp/test/completed.json"
])
def test_invalid_record_path_blocked(key):
    s3 = Mock()

    with pytest.raises(
        RuntimeError, match="INVALID_CUTOVER_RECORD_KEY"
    ):
        load_cutover_baseline(s3, BUCKET, key)

    s3.get_object.assert_not_called()


@pytest.mark.parametrize("stage,field", [
    ("notice", "notice_run_id"),
    ("photo", "photo_run_id"),
    ("photo_bronze", "bronze_run_id"),
    ("shelter", "shelter_run_id"),
])
def test_runtime_cutover_guard(record, baseline, stage, field):
    s3 = make_s3(record)

    prod = replace(
        PROD, migration_record_key=KEY
    )

    with pytest.raises(
        RuntimeError, match="ALREADY_MIGRATED_RUN"
    ):
        validate_cutover_run(
            s3, BUCKET, prod, baseline[field], stage
        )

    assert validate_cutover_run(
        s3, BUCKET, prod, NEW_RUN_ID, stage
    ) == "ALLOWED"


@pytest.mark.parametrize("stage", [
    "notice", "photo", "photo_bronze", "shelter"
])
def test_test_environment_unchanged(stage):
    s3 = Mock()

    assert validate_cutover_run(
        s3, BUCKET, TEST, RUN_ID, stage
    ) == "TEST_UNCHANGED"

    s3.get_object.assert_not_called()


def test_unconfigured_prod_blocked():
    s3 = Mock()

    with pytest.raises(
        RuntimeError, match="INVALID_CUTOVER_RECORD_KEY"
    ):
        validate_cutover_run(
            s3, BUCKET, replace(PROD, migration_record_key=""),
            NEW_RUN_ID, "notice"
        )

    s3.get_object.assert_not_called()


def test_prod_activation_still_blocked(monkeypatch):
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)
    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        get_silver_environment("prod")

    assert get_silver_environment("test") == TEST

@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_prod_invalid_activation_blocked(monkeypatch, value):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", value)

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        get_silver_environment("prod")

    assert get_silver_environment("test") == TEST


def test_prod_explicit_activation(monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")

    config = get_silver_environment("prod")

    assert config == PROD
    assert config.migration_record_key == (
        "silver/rescue/migration/"
        "silver-prod-20261201/completed.json"
    )

    assert get_silver_environment("test") == TEST
