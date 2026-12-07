import argparse
import json

from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.shelter_detail_apply import (
    SCHEMA,
    TEST_TABLE,
    TEST_LOCATION,
    validate_detail_table,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    got = get_aws_catalog(profile=args.profile)
    catalog = got[0] if isinstance(got, tuple) else got

    exists = catalog.table_exists(TEST_TABLE)

    result = {
        "mode": "APPLY" if args.apply else "DRY_RUN",
        "table": TEST_TABLE,
        "location": TEST_LOCATION,
        "column_count": len(SCHEMA),
        "exists": exists,
        "created": False,
    }

    if exists:
        table = catalog.load_table(TEST_TABLE)
        validate_detail_table(table)

    elif args.apply:
        table = catalog.create_table(
            TEST_TABLE,
            schema=SCHEMA,
            location=TEST_LOCATION,
        )

        validate_detail_table(table)
        result["created"] = True

    print(json.dumps(result, indent=2))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
