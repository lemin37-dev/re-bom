import runpy
from unittest.mock import Mock

import pytest


migration = runpy.run_path(
    "scripts/storage/rebom_migrate_prod_silver.py"
)

validate = migration["validate_target_ownership"]

PLAN = [{"target_table": "prod.notice_table"}]


def test_missing_target_allowed():
    catalog = Mock()
    catalog.table_exists.return_value = False

    assert validate(catalog, PLAN, "migration-001") is True

    catalog.load_table.assert_not_called()


@pytest.mark.parametrize(
    "owner, expected_pass",
    [
        ("migration-001", True),
        ("migration-002", False),
        (None, False),
    ],
)
def test_existing_target_ownership(owner, expected_pass):
    catalog = Mock()
    catalog.table_exists.return_value = True

    target = catalog.load_table.return_value
    target.properties = (
        {"rebom.migration.id": owner}
        if owner is not None
        else {}
    )

    if expected_pass:
        assert validate(catalog, PLAN, "migration-001") is True
    else:
        with pytest.raises(
            RuntimeError,
            match="TARGET_MIGRATION_OWNER_MISMATCH",
        ):
            validate(catalog, PLAN, "migration-001")

    target.refresh.assert_called_once()


@pytest.mark.parametrize("migration_id", [None, "", " "])
def test_invalid_migration_id_blocked(migration_id):
    catalog = Mock()

    with pytest.raises(
        RuntimeError,
        match="INVALID_MIGRATION_ID",
    ):
        validate(catalog, PLAN, migration_id)

    catalog.table_exists.assert_not_called()
