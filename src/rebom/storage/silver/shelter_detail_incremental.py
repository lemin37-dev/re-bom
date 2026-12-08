from rebom.storage.silver.shelter_coordinate_quality import mark_coordinate_conflicts
from rebom.storage.silver.shelter_coordinate_recovery import propose_coordinate_recovery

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


def prepare_shelter_detail_delta(
    merged_rows,
    previous_rows,
    *,
    recovery_evidence=None,
):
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

    recovery = {
        "recovery_candidates": [],
        "blocked": [],
    }

    if recovery_evidence is not None:
        recovery = propose_coordinate_recovery(
            checked,
            recovery_evidence,
        )

        recovered_keys = {
            row["care_reg_no"]
            for row in recovery["recovery_candidates"]
        }

        for row in checked:
            if row["care_reg_no"] in recovered_keys:
                row["coordinate_status"] = "range_valid"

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
        "coordinate_recovery": recovery,
        "insert_rows": inserts,
        "update_rows": updates,
        "delta_rows": inserts + updates,
        "unchanged_keys": unchanged,
        "deferred_keys": deferred,
        "deleted_count": 0,
    }


def prepare_approved_shelter_detail_delta(
    merged_rows,
    previous_rows,
    *,
    recovery_evidence=None,
    now,
    max_age_days=30,
):
    from rebom.storage.silver.shelter_recovery_approval import (
        filter_approved_evidence,
    )

    accepted, rejected = filter_approved_evidence(
        recovery_evidence or {},
        now,
        max_age_days,
    )

    result = prepare_shelter_detail_delta(
        merged_rows,
        previous_rows,
        recovery_evidence=accepted,
    )

    result["recovery_approval"] = {
        "accepted_keys": sorted(accepted),
        "rejected": rejected,
    }

    return result
