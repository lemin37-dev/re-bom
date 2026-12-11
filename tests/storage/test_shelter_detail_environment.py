from unittest.mock import Mock

import pytest

from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.shelter_detail_apply import (
    SCHEMA,
    validate_detail_table,
)
from rebom.storage.silver.shelter_detail_writer_lock import (
    shelter_detail_writer_lock,
)


BUCKET = "rebom-data-559987919299"


@pytest.fixture
def configs(monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")

    return {
        name: get_silver_environment(name)
        for name in ("test", "prod")
    }


def make_table(config):
    table = Mock()
    table.name.return_value = tuple(config.shelter_detail_table.split("."))
    table.location.return_value = config.auxiliary_table_location(
        config.shelter_detail_table
    )
    table.schema.return_value.as_arrow.return_value = SCHEMA

    return table


@pytest.mark.parametrize("environment", ["test", "prod"])
def test_correct_table(configs, environment):
    validate_detail_table(
        make_table(configs[environment]),
        environment=environment,
    )


@pytest.mark.parametrize("source,target", [
    ("test", "prod"),
    ("prod", "test"),
])
def test_cross_environment_blocked(configs, source, target):
    with pytest.raises(RuntimeError, match="DETAIL_TABLE_NAME_MISMATCH"):
        validate_detail_table(
            make_table(configs[source]),
            environment=target,
        )


def test_wrong_location_blocked(configs):
    table = make_table(configs["prod"])
    table.location.return_value = configs["test"].auxiliary_table_location(
        configs["test"].shelter_detail_table
    )

    with pytest.raises(RuntimeError, match="DETAIL_TABLE_LOCATION_MISMATCH"):
        validate_detail_table(table, environment="prod")


def test_prod_disabled(configs, monkeypatch):
    table = make_table(configs["prod"])

    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        validate_detail_table(table, environment="prod")


@pytest.mark.parametrize("environment", ["test", "prod"])
def test_environment_lock(configs, environment):
    s3 = Mock()
    s3.put_object.return_value = {"ETag": '"test-etag"'}

    with shelter_detail_writer_lock(
        s3, BUCKET, "test-run", environment=environment
    ):
        pass

    expected = configs[environment].shelter_detail_lock_key

    assert s3.put_object.call_args.kwargs["Key"] == expected
    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert s3.delete_object.call_args.kwargs["Key"] == expected
    assert s3.delete_object.call_args.kwargs["IfMatch"] == '"test-etag"'


def test_prod_lock_disabled(monkeypatch):
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)
    s3 = Mock()

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        with shelter_detail_writer_lock(
            s3, BUCKET, "test-run", environment="prod"
        ):
            pass

    s3.put_object.assert_not_called()
    s3.delete_object.assert_not_called()


def test_wrong_bucket_blocked():
    s3 = Mock()

    with pytest.raises(RuntimeError, match="DETAIL_BUCKET_MISMATCH"):
        with shelter_detail_writer_lock(s3, "wrong-bucket", "test-run"):
            pass

    s3.put_object.assert_not_called()
