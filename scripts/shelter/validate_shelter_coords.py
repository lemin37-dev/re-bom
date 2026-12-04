import argparse
import csv
import json
import os
import time
import urllib.request
import urllib.parse
import urllib.error

from collections import Counter
from datetime import datetime
from pathlib import Path

from rebom.storage.cleaning.shelter_coordinate_quality import (
    clean_address,
    canonical,
    distance_m,
    valid,
    classify_coordinate,
    policy_proposal,
)


def lookup(address, key, cache):
    if address in cache:
        return cache[address]

    params = urllib.parse.urlencode({
        "query": address,
        "analyze_type": "exact",
    })

    req = urllib.request.Request(
        "https://dapi.kakao.com/v2/local/search/address.json?" + params,
        headers={"Authorization": f"KakaoAK {key}"},
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.load(response)

        result = data["meta"]["total_count"], data["documents"], ""
        cache[address] = result
        return result

    except urllib.error.HTTPError as e:
        return 0, [], f"HTTP_{e.code}"

    except (OSError, ValueError) as e:
        return 0, [], type(e).__name__

    finally:
        time.sleep(0.15)


def read_source(table_name, profile, snapshot_id):
    from rebom.storage.silver.aws_catalog import get_aws_catalog

    got = get_aws_catalog(profile=profile)
    catalog = next(x for x in got if hasattr(x, "load_table")) if isinstance(got, tuple) else got

    table = catalog.load_table(table_name)

    if snapshot_id is None:
        snapshot_id = table.current_snapshot().snapshot_id

    fields = (
        "care_reg_no",
        "care_name",
        "care_address",
        "latitude",
        "longitude",
        "coordinate_status",
    )

    rows = table.scan(
        snapshot_id=snapshot_id,
        selected_fields=fields,
    ).to_arrow().to_pylist()

    rows.sort(key=lambda r: str(r["care_reg_no"]))

    ids = [r["care_reg_no"] for r in rows]

    if any(not x for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("INVALID_SOURCE_KEYS")

    return snapshot_id, rows


def validate_row(row, key, cache):
    address, reason = clean_address(row["care_address"] or "")

    result = {
        **row,
        "query_address": address,
        "matched_address": "",
        "match_count": 0,
        "address_check": "",
        "kakao_latitude": None,
        "kakao_longitude": None,
        "distance_m": None,
        "validation_result": reason,
        "api_error": "",
    }

    if not reason:
        count, docs, error = lookup(address, key, cache)

        result["match_count"] = count
        result["api_error"] = error

        if error:
            result["validation_result"] = "API_ERROR"

        elif count == 0:
            result["validation_result"] = "NO_MATCH"

        elif count != 1 or len(docs) != 1:
            result["validation_result"] = "AMBIGUOUS"

        else:
            doc = docs[0]

            lat = float(doc["y"])
            lng = float(doc["x"])

            result["matched_address"] = doc["address_name"]
            result["kakao_latitude"] = lat
            result["kakao_longitude"] = lng

            returned = [
                doc.get("address_name", ""),
                (doc.get("road_address") or {}).get("address_name", ""),
                (doc.get("address") or {}).get("address_name", ""),
            ]

            address_match = any(
                canonical(address) == canonical(value)
                for value in returned if value
            )

            result["address_check"] = (
                "MATCH" if address_match else "REVIEW"
            )

            kakao_valid = valid(lat, lng)
            distance = None

            old_lat = row["latitude"]
            old_lng = row["longitude"]

            if (
                old_lat is not None
                and old_lng is not None
                and valid(old_lat, old_lng)
                and kakao_valid
            ):
                distance = distance_m(old_lat, old_lng, lat, lng)
                result["distance_m"] = round(distance, 2)

            result["validation_result"] = classify_coordinate(
                row["coordinate_status"],
                address_match,
                kakao_valid,
                distance,
            )

    result["policy_proposal"] = policy_proposal(
        row["coordinate_status"],
        result["validation_result"],
    )

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=os.environ.get("AWS_PROFILE", "rebom-seoul"))
    parser.add_argument("--table", default="rebom_silver.silver_shelter_detail_b_test")
    parser.add_argument("--snapshot-id", type=int)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    if args.limit < 0:
        parser.error("--limit must be nonnegative")

    snapshot_id, rows = read_source(
        args.table, args.profile, args.snapshot_id
    )

    print("TABLE:", args.table)
    print("SNAPSHOT_ID:", snapshot_id)
    print("SOURCE_COUNT:", len(rows))

    if args.limit:
        rows = rows[:args.limit]

    if args.preview:
        for row in rows:
            address, reason = clean_address(row["care_address"] or "")
            print("BEFORE:", row["care_address"])
            print("AFTER :", address or reason)

        print("PREVIEW_COUNT:", len(rows))
        print("API_CALLS: 0")
        return 0

    key = os.environ["KAKAO_REST_API_KEY"]
    cache = {}
    results = []

    for i, row in enumerate(rows, 1):
        result = validate_row(row, key, cache)
        result["snapshot_id"] = str(snapshot_id)
        results.append(result)

        print(f"[{i}/{len(rows)}] {result['validation_result']}")

        if result["api_error"] in {"HTTP_401", "HTTP_403", "HTTP_429"}:
            print("STOPPED: AUTHORIZATION_OR_QUOTA")
            break

    if not results:
        print("NO_SOURCE_ROWS")
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = args.output_dir / f"shelter_quality_{stamp}.csv"

    with output.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)

    status = Counter(r["validation_result"] for r in results)
    policy = Counter(r["policy_proposal"] for r in results)

    print("=" * 50)
    print("TARGET:", len(rows))
    print("PROCESSED:", len(results))
    print("UNIQUE_API_RESULTS:", len(cache))

    for name, count in sorted(status.items()):
        print(f"{name}: {count}")

    print("POLICY_PROPOSAL:", dict(policy))
    print("CSV:", output)
    print("AWS_WRITE: NONE")
    print("RDS_WRITE: NONE")

    complete = len(results) == len(rows)
    errors = status["API_ERROR"]

    print("API_ERRORS:", errors)
    print("COMPLETE:", complete)

    return 0 if complete and errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
