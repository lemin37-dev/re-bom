from rebom.storage.silver.shelter_coordinate_quality import mark_coordinate_conflicts

DETAIL_FIELDS = (
    "latitude",
    "longitude",
    "facility_type",
    "weekday_open_time",
    "weekday_close_time",
    "weekend_open_time",
    "weekend_close_time",
    "closed_days",
    "source_updated_date",
    "coordinate_status",
)

BASE_FIELDS = (
    "care_name",
    "care_address",
    "care_tel",
    "org_name",
)

COORD_FIELDS = (
    "latitude",
    "longitude",
    "coordinate_status",
)


def prepare_shelter_detail_delta(merged_rows, previous_rows):
    previous = {}

    for row in previous_rows:
        key = row["care_reg_no"]

        if not key or key in previous:
            raise ValueError("INVALID_PREVIOUS_KEY")

        previous[key] = dict(row)

    inserts = []
    updates = []
    unchanged = []
    deferred = []
    seen = set()

    for row in merged_rows:
        key = row["care_reg_no"]

        if not key or key in seen:
            raise ValueError("INVALID_INCOMING_KEY")

        seen.add(key)
        old = previous.get(key)

        if row.get("detail_status") != "matched":
            deferred.append(key)

            if old and old.get("care_address") != row.get("care_address"):
                candidate = dict(old)
                candidate["care_address"] = row.get("care_address")
                candidate["latitude"] = None
                candidate["longitude"] = None
                candidate["coordinate_status"] = "address_changed"

                if candidate != old:
                    updates.append(candidate)

            continue

        old_date = old.get("source_updated_date") if old else None
        new_date = row.get("source_updated_date")

        if old_date and (not new_date or new_date < old_date):
            deferred.append(key)
            continue

        candidate = {"care_reg_no": key}

        for field in BASE_FIELDS + DETAIL_FIELDS:
            candidate[field] = old.get(field) if old else None

        address_changed = bool(
            old and old.get("care_address") != row.get("care_address")
        )

        for field in BASE_FIELDS + DETAIL_FIELDS:
            if field in COORD_FIELDS:
                continue

            if row.get(field) is not None:
                candidate[field] = row[field]

        if row.get("coordinate_status") == "range_valid":
            for field in COORD_FIELDS:
                candidate[field] = row.get(field)

        elif address_changed or row.get("coordinate_status") in (
            "address_conflict",
            "address_missing",
        ):
            candidate["latitude"] = None
            candidate["longitude"] = None
            candidate["coordinate_status"] = row.get("coordinate_status")

        elif not old or old.get("latitude") is None:
            for field in COORD_FIELDS:
                candidate[field] = row.get(field)

        if old is None:
            inserts.append(candidate)
        elif candidate != old:
            updates.append(candidate)
        else:
            unchanged.append(key)

    projected = dict(previous)

    for row in inserts + updates:
        projected[row["care_reg_no"]] = row

    checked, coordinate_conflicts = mark_coordinate_conflicts(
        list(projected.values())
    )

    inserts = []
    updates = []

    for row in checked:
        key = row["care_reg_no"]

        if key not in previous:
            inserts.append(row)
        elif row != previous[key]:
            updates.append(row)

    changed = {
        row["care_reg_no"]
        for row in inserts + updates
    }

    unchanged = sorted(
        key for key in seen
        if key in previous
        and key not in changed
        and key not in deferred
    )

    return {
        "coordinate_conflicts": coordinate_conflicts,
        "insert_rows": inserts,
        "update_rows": updates,
        "delta_rows": inserts + updates,
        "unchanged_keys": unchanged,
        "deferred_keys": deferred,
        "deleted_count": 0,
    }
