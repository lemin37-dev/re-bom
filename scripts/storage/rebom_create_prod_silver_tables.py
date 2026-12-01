"""Prepare production Silver Iceberg table creation."""

import argparse
import json

from rebom.storage.silver.environment_config import TEST, PROD


def build_plan():
    fields = (
        "notice_table",
        "history_table",
        "image_table",
        "image_history_table",
        "shelter_table",
    )

    plan = []

    for field in fields:
        source_table = getattr(TEST, field)
        target_table = getattr(PROD, field)

        if field in ("notice_table", "history_table"):
            source_location = TEST.table_location(source_table)
            target_location = PROD.table_location(target_table)
        else:
            source_location = TEST.auxiliary_table_location(source_table)
            target_location = PROD.auxiliary_table_location(target_table)

        plan.append({
            "kind": field,
            "source_table": source_table,
            "source_location": source_location,
            "target_table": target_table,
            "target_location": target_location,
        })

    validate_plan(plan)
    return plan


def validate_plan(plan):
    if len(plan) != 5:
        raise RuntimeError("INVALID_TABLE_COUNT")

    source_tables = {row["source_table"] for row in plan}
    target_tables = {row["target_table"] for row in plan}
    source_locations = {row["source_location"] for row in plan}
    target_locations = {row["target_location"] for row in plan}

    if any(len(values) != 5 for values in (
        source_tables,
        target_tables,
        source_locations,
        target_locations,
    )):
        raise RuntimeError("DUPLICATE_TABLE_OR_LOCATION")

    if source_tables & target_tables:
        raise RuntimeError("TABLE_ENVIRONMENT_COLLISION")

    if source_locations & target_locations:
        raise RuntimeError("LOCATION_ENVIRONMENT_COLLISION")

    for row in plan:
        if not row["source_location"].startswith(
            "s3://rebom-data-559987919299/bench_tmp/b-storage-test/"
        ):
            raise RuntimeError("INVALID_SOURCE_LOCATION")

        if not row["target_location"].startswith(
            "s3://rebom-data-559987919299/silver/rescue/iceberg/"
        ):
            raise RuntimeError("INVALID_TARGET_LOCATION")

        if row["target_table"].endswith("_test"):
            raise RuntimeError("INVALID_PROD_TABLE_NAME")


def schema_signature(schema):
    return schema.as_arrow().remove_metadata()


def validate_created_table(source, target, expected_location):
    if target.location().rstrip("/") != expected_location.rstrip("/"):
        raise RuntimeError("TARGET_LOCATION_MISMATCH")

    if not schema_signature(source.schema()).equals(
        schema_signature(target.schema()),
        check_metadata=False,
    ):
        raise RuntimeError("TARGET_SCHEMA_MISMATCH")

    if source.metadata.format_version != target.metadata.format_version:
        raise RuntimeError("TARGET_FORMAT_VERSION_MISMATCH")

    if target.spec().fields:
        raise RuntimeError("UNEXPECTED_TARGET_PARTITION")

    if target.sort_order().fields:
        raise RuntimeError("UNEXPECTED_TARGET_SORT_ORDER")

    if target.current_snapshot() is not None:
        raise RuntimeError("TARGET_TABLE_NOT_EMPTY")


def create_empty_table(
    catalog, source, target_name, target_location, *, migration_id=None
):
    if catalog.table_exists(target_name):
        raise RuntimeError(f"TARGET_ALREADY_EXISTS: {target_name}")

    if source.metadata.format_version != 2:
        raise RuntimeError("UNSUPPORTED_FORMAT_VERSION")

    if source.spec().fields:
        raise RuntimeError("PARTITIONED_SOURCE_REQUIRES_REVIEW")

    if source.sort_order().fields:
        raise RuntimeError("SORTED_SOURCE_REQUIRES_REVIEW")

    properties = {"format-version": "2"}

    if migration_id is not None:
        if not isinstance(migration_id, str) or not migration_id.strip():
            raise RuntimeError("INVALID_MIGRATION_ID")
        properties["rebom.migration.id"] = migration_id

    target = catalog.create_table(
        identifier=target_name,
        schema=source.schema(),
        location=target_location,
        properties=properties,
    )

    validate_created_table(source, target, target_location)

    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if args.apply:
        raise RuntimeError("PROD_CREATE_DISABLED")

    plan = build_plan()

    print(json.dumps(plan, ensure_ascii=False, indent=2))
    print("TABLE_COUNT:", len(plan))
    print("MODE: PLAN")
    print("AWS_ACCESS: FALSE")
    print("PROD_TABLE_CREATE_PLAN: PASS")


if __name__ == "__main__":
    main()
