from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from rebom.ingestion.shelter_environment import SHELTER_BUCKET
from rebom.storage.gold.shelter_execution import (
    gold_writer_lock,
    check_gold_order,
    save_gold_state,
)
from rebom.ingestion.storage import LocalStore


RUN = "20261207T105143-c591bb09"
NEW_RUN = "20261207T115143-a591bb09"
OLD_RUN = "20261206T105143-c591bb09"


def test_first_run(tmp_path):
    store = LocalStore(tmp_path)

    assert check_gold_order(store, RUN, 100) == "FIRST_RUN"


def test_state_and_retry(tmp_path):
    store = LocalStore(tmp_path)

    state = save_gold_state(
        store, RUN, 100, "gold-run-1", 200, "v1"
    )

    assert state["gold_snapshot_id"] == 200
    assert check_gold_order(store, RUN, 100) == "RETRY"
    assert check_gold_order(store, NEW_RUN, 101) == "ALLOWED"

    with pytest.raises(RuntimeError, match="STALE_GOLD_INPUT"):
        check_gold_order(store, OLD_RUN, 99)

    with pytest.raises(RuntimeError, match="GOLD_INPUT_SNAPSHOT_CONFLICT"):
        check_gold_order(store, RUN, 101)

    with pytest.raises(RuntimeError, match="GOLD_INPUT_RUN_CONFLICT"):
        check_gold_order(store, "20261207T105143-a591bb09", 100)


def test_environment_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")

    store = LocalStore(tmp_path)

    save_gold_state(
        store, RUN, 100, "gold-run-1", 200, "v1"
    )

    assert check_gold_order(
        store, RUN, 100, environment="prod"
    ) == "FIRST_RUN"


def test_lock_release():
    s3 = Mock()
    s3.put_object.return_value = {"ETag": '"etag"'}

    with gold_writer_lock(s3, SHELTER_BUCKET, RUN):
        pass

    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert s3.delete_object.call_args.kwargs["IfMatch"] == '"etag"'
    assert s3.delete_object.call_args.kwargs["Key"] == (
        "gold/_test/locks/shelter_serving.lock.json"
    )


def test_lock_release_on_failure():
    s3 = Mock()
    s3.put_object.return_value = {"ETag": '"etag"'}

    with pytest.raises(ValueError):
        with gold_writer_lock(s3, SHELTER_BUCKET, RUN):
            raise ValueError("SIMULATED_FAILURE")

    s3.delete_object.assert_called_once()


def test_concurrent_writer_blocked():
    s3 = Mock()
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": "PreconditionFailed"}},
        "PutObject",
    )

    with pytest.raises(RuntimeError, match="SHELTER_GOLD_WRITER_LOCKED"):
        with gold_writer_lock(s3, SHELTER_BUCKET, RUN):
            pass

    s3.delete_object.assert_not_called()


def test_prod_disabled(monkeypatch):
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)
    s3 = Mock()

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        with gold_writer_lock(s3, SHELTER_BUCKET, RUN, "prod"):
            pass

    s3.put_object.assert_not_called()
