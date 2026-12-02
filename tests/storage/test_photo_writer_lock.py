import json
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from rebom.storage.silver.environment_config import TEST, PROD
from rebom.storage.silver.photo_writer_lock import photo_writer_lock


def make_s3():
    s3 = Mock()
    s3.put_object.return_value = {"ETag": '"test-etag"'}
    return s3


@pytest.mark.parametrize("environment", ["test", "prod"])
def test_lock_acquire_release(environment, monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")
    s3 = make_s3()
    config = TEST if environment == "test" else PROD

    with photo_writer_lock(s3, "bucket", environment, "run-1"):
        kwargs = s3.put_object.call_args.kwargs
        assert kwargs["Key"] == config.photo_lock_key
        assert kwargs["IfNoneMatch"] == "*"

        record = json.loads(kwargs["Body"])
        assert record["run_id"] == "run-1"
        assert record["owner"]
        assert record["acquired_at"]

        s3.delete_object.assert_not_called()

    s3.delete_object.assert_called_once_with(
        Bucket="bucket",
        Key=config.photo_lock_key,
        IfMatch='"test-etag"',
    )


@pytest.mark.parametrize("code", [
    "PreconditionFailed",
    "412",
    "ConditionalRequestConflict",
    "409",
])
def test_lock_conflict(code):
    s3 = make_s3()
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": code, "Message": "locked"}},
        "PutObject",
    )

    with pytest.raises(RuntimeError, match="PHOTO_WRITER_LOCKED"):
        with photo_writer_lock(s3, "bucket", "test", "run-2"):
            pytest.fail("LOCKED_WRITER_ENTERED")

    s3.delete_object.assert_not_called()


def test_lock_released_on_exception():
    s3 = make_s3()

    with pytest.raises(ValueError, match="PIPELINE_FAILED"):
        with photo_writer_lock(s3, "bucket", "test", "run-1"):
            raise ValueError("PIPELINE_FAILED")

    s3.delete_object.assert_called_once_with(
        Bucket="bucket",
        Key=TEST.photo_lock_key,
        IfMatch='"test-etag"',
    )


def test_prod_disabled(monkeypatch):
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)
    s3 = make_s3()

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        with photo_writer_lock(s3, "bucket", "prod", "run-1"):
            pytest.fail("PROD_WRITER_ENTERED")

    s3.put_object.assert_not_called()
    s3.delete_object.assert_not_called()


def test_unexpected_s3_error():
    s3 = make_s3()
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "denied"}},
        "PutObject",
    )

    with pytest.raises(ClientError, match="AccessDenied"):
        with photo_writer_lock(s3, "bucket", "test", "run-1"):
            pytest.fail("UNAUTHORIZED_WRITER_ENTERED")

    s3.delete_object.assert_not_called()


class StatefulS3:
    def __init__(self):
        self.objects = {}
        self.sequence = 0

    def put_object(self, **kwargs):
        key = (kwargs["Bucket"], kwargs["Key"])
        assert kwargs["IfNoneMatch"] == "*"

        if key in self.objects:
            raise ClientError(
                {"Error": {"Code": "PreconditionFailed"}},
                "PutObject",
            )

        self.sequence += 1
        etag = f'"etag-{self.sequence}"'
        self.objects[key] = etag
        return {"ETag": etag}

    def delete_object(self, **kwargs):
        key = (kwargs["Bucket"], kwargs["Key"])

        if self.objects.get(key) != kwargs["IfMatch"]:
            raise ClientError(
                {"Error": {"Code": "PreconditionFailed"}},
                "DeleteObject",
            )

        del self.objects[key]


@pytest.mark.parametrize("second_run", ["run-1", "run-2"])
def test_concurrent_writer_blocked(second_run):
    s3 = StatefulS3()

    with photo_writer_lock(s3, "bucket", "test", "run-1"):
        with pytest.raises(RuntimeError, match="PHOTO_WRITER_LOCKED"):
            with photo_writer_lock(s3, "bucket", "test", second_run):
                pytest.fail("SECOND_WRITER_ENTERED")

        assert len(s3.objects) == 1

    assert not s3.objects

    with photo_writer_lock(s3, "bucket", "test", second_run):
        assert len(s3.objects) == 1

    assert not s3.objects


def test_environment_isolation(monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")
    s3 = StatefulS3()

    with photo_writer_lock(s3, "bucket", "test", "run-1"):
        with photo_writer_lock(s3, "bucket", "prod", "run-2"):
            assert len(s3.objects) == 2

    assert not s3.objects


def test_replaced_lock_cannot_be_deleted():
    s3 = StatefulS3()
    key = ("bucket", TEST.photo_lock_key)

    with pytest.raises(ClientError, match="PreconditionFailed"):
        with photo_writer_lock(s3, "bucket", "test", "run-1"):
            s3.objects[key] = '"another-owner-etag"'

    assert s3.objects[key] == '"another-owner-etag"'


@pytest.mark.parametrize(
    "config,environment",
    [
        (TEST, None),
        (PROD, None),
        (PROD, "test"),
        (TEST, "prod"),
    ],
)
def test_pipeline_rejects_wrong_environment(config, environment, monkeypatch):
    from io import BytesIO
    from rebom.storage.silver import photo_pipeline

    s3 = make_s3()
    run_id = "20261202T030000-abcdef"

    s3.get_object.return_value = {
        "Body": BytesIO(json.dumps({"run_id": run_id}).encode())
    }

    monkeypatch.setattr(
        photo_pipeline,
        "load_photo_manifest",
        lambda path: {"run_id": run_id, "status": "ok", "rows": []},
    )

    monkeypatch.setattr(
        photo_pipeline,
        "decide_photo_manifest",
        lambda source: {"decision": "APPLY"},
    )

    protected = Mock()
    monkeypatch.setattr(
        photo_pipeline,
        "_process_photo_manifest_locked",
        protected,
    )

    with pytest.raises(
        RuntimeError,
        match="PHOTO_WRITER_LOCK_ENVIRONMENT_REQUIRED",
    ):
        photo_pipeline.process_photo_manifest(
            s3=s3,
            catalog=Mock(),
            bucket="rebom-data-559987919299",
            manifest_key=f"bronze/rescue/image_runs/dt=2026-12-02/run_id={run_id}/manifest.json",
            table_name=config.image_table,
            expected_location=config.auxiliary_table_location(config.image_table),
            journal_prefix=config.photo_journal_prefix,
            history_table_name=config.image_history_table,
            expected_history_location=config.auxiliary_table_location(config.image_history_table),
            apply=True,
            environment=environment,
        )

    protected.assert_not_called()
    s3.put_object.assert_not_called()
    s3.delete_object.assert_not_called()


@pytest.mark.parametrize(
    "case,error",
    [
        ("wrong_location", "PHOTO_WRITER_LOCK_LOCATION_MISMATCH"),
        ("wrong_bucket", "PHOTO_WRITER_LOCK_BUCKET_MISMATCH"),
        ("alias_without_environment", "PHOTO_WRITER_LOCK_ENVIRONMENT_REQUIRED"),
    ],
)
def test_pipeline_location_guard(case, error, monkeypatch):
    from io import BytesIO
    from rebom.storage.silver import photo_pipeline

    s3 = make_s3()
    run_id = "20261202T030000-abcdef"

    s3.get_object.return_value = {
        "Body": BytesIO(json.dumps({"run_id": run_id}).encode())
    }

    monkeypatch.setattr(
        photo_pipeline,
        "load_photo_manifest",
        lambda path: {"run_id": run_id, "status": "ok", "rows": []},
    )

    monkeypatch.setattr(
        photo_pipeline,
        "decide_photo_manifest",
        lambda source: {"decision": "APPLY"},
    )

    protected = Mock()
    monkeypatch.setattr(
        photo_pipeline,
        "_process_photo_manifest_locked",
        protected,
    )

    config = TEST
    bucket = "rebom-data-559987919299"
    table_name = config.image_table
    location = config.auxiliary_table_location(table_name)
    environment = "test"

    if case == "wrong_location":
        location = "s3://another-bucket/invalid"
    elif case == "wrong_bucket":
        bucket = "another-bucket"
    elif case == "alias_without_environment":
        table_name = "photo_alias"
        environment = None

    with pytest.raises(RuntimeError, match=error):
        photo_pipeline.process_photo_manifest(
            s3=s3,
            catalog=Mock(),
            bucket=bucket,
            manifest_key=f"bronze/rescue/image_runs/dt=2026-12-02/run_id={run_id}/manifest.json",
            table_name=table_name,
            expected_location=location,
            journal_prefix=config.photo_journal_prefix,
            apply=True,
            environment=environment,
        )

    protected.assert_not_called()
    s3.put_object.assert_not_called()


@pytest.mark.parametrize("apply", [True, False])
def test_pipeline_lock_scope(apply, monkeypatch):
    from io import BytesIO
    from rebom.storage.silver import photo_pipeline

    s3 = make_s3()
    run_id = "20261202T030000-abcdef"

    s3.get_object.return_value = {
        "Body": BytesIO(json.dumps({"run_id": run_id}).encode())
    }

    monkeypatch.setattr(
        photo_pipeline,
        "load_photo_manifest",
        lambda path: {"run_id": run_id, "status": "ok", "rows": []},
    )

    monkeypatch.setattr(
        photo_pipeline,
        "decide_photo_manifest",
        lambda source: {"decision": "APPLY"},
    )

    def protected(**kwargs):
        assert s3.put_object.call_count == int(apply)
        s3.delete_object.assert_not_called()
        return {"result": "PASS"}

    monkeypatch.setattr(
        photo_pipeline,
        "_process_photo_manifest_locked",
        protected,
    )

    result = photo_pipeline.process_photo_manifest(
        s3=s3,
        catalog=Mock(),
        bucket="rebom-data-559987919299",
        manifest_key=f"bronze/rescue/image_runs/dt=2026-12-02/run_id={run_id}/manifest.json",
        table_name=TEST.image_table,
        expected_location=TEST.auxiliary_table_location(TEST.image_table),
        journal_prefix=TEST.photo_journal_prefix,
        apply=apply,
        environment="test",
    )

    assert result["result"] == "PASS"
    assert s3.delete_object.call_count == int(apply)
