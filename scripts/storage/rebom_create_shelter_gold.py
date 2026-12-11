import argparse
import json

from rebom.common.gold_catalog import get_gold_environment
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.gold.shelter_serving import (
    TABLE,
    SCHEMA,
    validate_gold_table,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument(
        "--environment", choices=["test", "prod"], default="test"
    )
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    get_silver_environment(args.environment)
    config = get_gold_environment(args.environment)

    table_name = config.table(TABLE)
    location = config.location(TABLE)

    catalog = get_aws_catalog(profile=args.profile)
    exists = catalog.table_exists(table_name)

    result = {
        "mode": "APPLY" if args.apply else "DRY_RUN",
        "environment": args.environment,
        "table": table_name,
        "location": location,
        "column_count": len(SCHEMA),
        "exists": exists,
        "created": False,
    }

    if exists:
        table = catalog.load_table(table_name)
        validate_gold_table(table, args.environment)

    elif args.apply:
        table = catalog.create_table(
            table_name,
            schema=SCHEMA,
            location=location,
        )

        validate_gold_table(table, args.environment)
        result["created"] = True

    print(json.dumps(result, indent=2))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
