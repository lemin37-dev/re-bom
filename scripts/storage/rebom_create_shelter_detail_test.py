import argparse
import json

from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.shelter_detail_apply import (
    SCHEMA,
    validate_detail_table,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--environment", choices=["test", "prod"], default="test")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    config = get_silver_environment(args.environment)
    table_name = config.shelter_detail_table
    location = config.auxiliary_table_location(table_name)

    got = get_aws_catalog(profile=args.profile)
    catalog = got[0] if isinstance(got, tuple) else got

    exists = catalog.table_exists(table_name)

    result = {
        "mode": "APPLY" if args.apply else "DRY_RUN",
        "environment": config.name,
        "table": table_name,
        "location": location,
        "column_count": len(SCHEMA),
        "exists": exists,
        "created": False,
    }

    if exists:
        table = catalog.load_table(table_name)
        validate_detail_table(table, environment=args.environment)

    elif args.apply:
        table = catalog.create_table(
            table_name,
            schema=SCHEMA,
            location=location,
        )

        validate_detail_table(table, environment=args.environment)
        result["created"] = True

    print(json.dumps(result, indent=2))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
