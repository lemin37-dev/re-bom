import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


migration = runpy.run_path(
    "scripts/storage/rebom_migrate_prod_silver.py"
)

validate = migration["validate_source_snapshots_current"]


@pytest.mark.parametrize(
    "snapshot_id, expected_pass",
    [
        (100, True),
        (200, False),
        (None, False),
    ],
)
def test_source_snapshot_guard(snapshot_id, expected_pass):
    catalog = Mock()
    table = catalog.load_table.return_value

    table.current_snapshot.return_value = (
        SimpleNamespace(snapshot_id=snapshot_id)
        if snapshot_id is not None
        else None
    )

    plan = [{
        "kind": "notice_table",
        "source_table": "rebom_silver.source_test",
        "source_snapshot_id": 100,
    }]

    if expected_pass:
        assert validate(catalog, plan) is True
    else:
        with pytest.raises(
            RuntimeError,
            match="SOURCE_SNAPSHOT_CHANGED",
        ):
            validate(catalog, plan)

    table.refresh.assert_called_once()
