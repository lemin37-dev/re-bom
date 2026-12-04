from collections import defaultdict
from itertools import combinations
from math import radians, sin, cos, asin, sqrt


def distance_m(a, b):
    lat1, lon1 = map(radians, (a["latitude"], a["longitude"]))
    lat2, lon2 = map(radians, (b["latitude"], b["longitude"]))

    h = (
        sin((lat2 - lat1) / 2) ** 2
        + cos(lat1) * cos(lat2)
        * sin((lon2 - lon1) / 2) ** 2
    )

    return 6371000 * 2 * asin(sqrt(min(1, max(0, h))))


def detect_coordinate_conflicts(rows, threshold_m=100):
    if threshold_m <= 0:
        raise ValueError("INVALID_DISTANCE_THRESHOLD")

    groups = defaultdict(list)

    for row in rows:
        if (
            row.get("care_address")
            and row.get("coordinate_status") == "range_valid"
            and row.get("latitude") is not None
            and row.get("longitude") is not None
        ):
            address = " ".join(row["care_address"].split())
            groups[address].append(row)

    conflicts = []

    for address, items in groups.items():
        if len(items) < 2:
            continue

        maximum = max(
            distance_m(a, b)
            for a, b in combinations(items, 2)
        )

        if maximum > threshold_m:
            conflicts.append({
                "address": address,
                "max_distance_m": round(maximum, 1),
                "care_reg_nos": sorted(
                    row["care_reg_no"] for row in items
                ),
            })

    return conflicts


def mark_coordinate_conflicts(rows, threshold_m=100):
    candidates = [dict(row) for row in rows]

    for row in candidates:
        if row.get("coordinate_status") == "coordinate_conflict":
            row["coordinate_status"] = "range_valid"

    conflicts = detect_coordinate_conflicts(
        candidates, threshold_m
    )

    blocked = {
        key
        for conflict in conflicts
        for key in conflict["care_reg_nos"]
    }

    for row in candidates:
        if row["care_reg_no"] in blocked:
            row["coordinate_status"] = "coordinate_conflict"

    return candidates, conflicts
