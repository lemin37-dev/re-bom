import runpy
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")
pytest.importorskip("pyiceberg")

from pyiceberg.catalog import load_catalog


ROOT = Path(__file__).resolve().parents[2]

CREATOR = runpy.run_path(str(
    ROOT / "scripts/storage/rebom_create_prod_silver_tables.py"
))

MIGRATION = runpy.run_path(str(
    ROOT / "scripts/storage/rebom_migrate_prod_silver.py"
))


@pytest.fixture
def local_migration(tmp_path):
    catalog = load_catalog(
        "migration_local",
        type="sql",
        uri=f"sqlite:///{(tmp_path / 'catalog.db').as_posix()}",
        warehouse=str(tmp_path / "warehouse"),
    )

    try:
        catalog.create_namespace("test")
        catalog.create_namespace("prod")

        samples = {
            "notice_table": {
                "desertion_no": "001",
                "weight_kg": 5.2,
            },
            "history_table": {
                "run_id": "run-001",
                "desertion_no": "001",
                "observed_on": "2026-12-01",
                "event_type": "INITIAL",
            },
            "image_table": {
                "desertion_no": "001",
                "image_slot": 1,
            },
            "image_history_table": {
                "desertion_no": "001",
                "image_slot": 1,
                "version": 1,
            },
            "shelter_table": {
                "care_reg_no": "S001",
                "care_name": "Test Shelter",
            },
        }

        expected = []

        for kind, row in samples.items():
            data = pa.Table.from_pylist([row])

            table = catalog.create_table(
                f"test.{kind}",
                schema=data.schema,
                location=str(tmp_path / "source" / kind),
                properties={"format-version": "2"},
            )

            table.append(data)
            table.refresh()

            expected.append({
                "kind": kind,
                "source_table": f"test.{kind}",
                "source_location": table.location().rstrip("/"),
                "target_table": f"prod.{kind}",
                "target_location": str(tmp_path / "target" / kind),
            })

        plan = MIGRATION["build_snapshot_plan"](
            catalog, expected
        )

        yield catalog, expected, plan

    finally:
        catalog.engine.dispose()


def test_production_plan_has_five_separate_targets():
    plan = CREATOR["build_plan"]()

    CREATOR["validate_plan"](plan)

    assert len(plan) == 5

    source = {row["source_table"] for row in plan}
    target = {row["target_table"] for row in plan}

    assert len(source) == len(target) == 5
    assert source.isdisjoint(target)

    for row in plan:
        assert "/bench_tmp/" in row["source_location"]
        assert "/silver/rescue/iceberg/" in row["target_location"]


def test_checksum_independent_of_row_order():
    rows = [
        {"id": "1", "value": 10},
        {"id": "2", "value": 20},
    ]

    checksum = MIGRATION["content_checksum"]

    assert checksum(rows, ("id",)) == checksum(
        list(reversed(rows)), ("id",)
    )


@pytest.mark.parametrize("rows", [
    [{"id": None}],
    [{"id": ""}],
    [{"id": "1"}, {"id": "1"}],
])
def test_invalid_keys_blocked(rows):
    with pytest.raises((ValueError, RuntimeError)):
        MIGRATION["index_rows"](rows, ("id",))


@pytest.mark.parametrize("target", [
    [],
    [{"id": "2", "value": 10}],
    [{"id": "1", "value": 99}],
    [{"id": "1", "value": 10}, {"id": "1", "value": 10}],
])
def test_migration_mismatch_blocked(target):
    source = [{"id": "1", "value": 10}]

    with pytest.raises((RuntimeError, ValueError)):
        MIGRATION["verify_migration"](
            source, target, ("id",)
        )


def test_plan_save_and_reload(local_migration, tmp_path):
    catalog, expected, plan = local_migration
    path = tmp_path / "plan.json"

    MIGRATION["save_migration_plan"](path, plan)

    loaded = MIGRATION["load_migration_plan"](path)

    assert loaded == plan

    MIGRATION["validate_saved_plan"](
        catalog, loaded, expected
    )


def test_five_table_migration_and_retry(local_migration):
    catalog, expected, plan = local_migration

    migrate = MIGRATION["migrate_all_tables"]
    create = CREATOR["create_empty_table"]

    first = migrate(catalog, plan, expected, create)
    second = migrate(catalog, plan, expected, create)

    assert len(first) == len(second) == 5
    assert all(row["action"] == "COPIED" for row in first)
    assert all(row["action"] == "REUSED" for row in second)

    for before, after in zip(first, second):
        assert before["status"] == after["status"] == "PASS"
        assert before["checksum"] == after["checksum"]
        assert before["target_snapshot_id"] == after["target_snapshot_id"]
        assert after["target_count"] == 1

    for row in plan:
        source = catalog.load_table(row["source_table"])

        assert source.current_snapshot().snapshot_id == row["source_snapshot_id"]
        assert source.scan().to_arrow().num_rows == 1


def test_partial_failure_recovery(local_migration):
    catalog, expected, plan = local_migration

    migrate = MIGRATION["migrate_all_tables"]
    create = CREATOR["create_empty_table"]

    def failing_create(catalog, source, name, location):
        if name == "prod.image_table":
            raise RuntimeError("SIMULATED_FAILURE")

        return create(catalog, source, name, location)

    with pytest.raises(RuntimeError, match="SIMULATED_FAILURE"):
        migrate(catalog, plan, expected, failing_create)

    assert catalog.table_exists("prod.notice_table")
    assert catalog.table_exists("prod.history_table")
    assert not catalog.table_exists("prod.image_table")

    recovered = migrate(catalog, plan, expected, create)

    actions = [row["action"] for row in recovered]

    assert actions.count("REUSED") == 2
    assert actions.count("COPIED") == 3

    repeated = migrate(catalog, plan, expected, create)

    assert all(row["action"] == "REUSED" for row in repeated)

    for row in plan:
        source = catalog.load_table(row["source_table"])
        target = catalog.load_table(row["target_table"])

        assert source.scan().to_arrow().num_rows == 1
        assert target.scan().to_arrow().num_rows == 1
        assert source.current_snapshot().snapshot_id == row["source_snapshot_id"]
