import pytest

from rebom.ingestion.storage import LocalStore
from rebom.storage.silver.shelter_detail_state import (
    check_run_order,
    save_run_state,
)

OLD = "20261201T030000-aaaaaaaa"
CURRENT = "20261202T030000-bbbbbbbb"
NEW = "20261203T030000-cccccccc"


def test_first_run(tmp_path):
    store = LocalStore(tmp_path)
    assert check_run_order(store, CURRENT) == "FIRST_RUN"


def test_same_run_retry(tmp_path):
    store = LocalStore(tmp_path)
    save_run_state(store, CURRENT, 123)

    assert check_run_order(store, CURRENT) == "RETRY"


def test_new_run_allowed(tmp_path):
    store = LocalStore(tmp_path)
    save_run_state(store, CURRENT, 123)

    assert check_run_order(store, NEW) == "ALLOWED"


def test_stale_run_blocked(tmp_path):
    store = LocalStore(tmp_path)
    save_run_state(store, CURRENT, 123)

    with pytest.raises(RuntimeError, match="STALE_DETAIL_RUN"):
        check_run_order(store, OLD)


def test_same_time_conflict(tmp_path):
    store = LocalStore(tmp_path)
    save_run_state(store, CURRENT, 123)

    with pytest.raises(RuntimeError, match="DETAIL_RUN_TIME_CONFLICT"):
        check_run_order(store, "20261202T030000-dddddddd")


def test_invalid_run_id(tmp_path):
    with pytest.raises(ValueError, match="INVALID_DETAIL_RUN_ID"):
        check_run_order(LocalStore(tmp_path), "invalid")
