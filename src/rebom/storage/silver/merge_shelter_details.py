from collections import Counter

from rebom.storage.silver.transform_shelter_detail import (
    transform_shelter_detail,
    clean_phone,
)


BASE_FIELDS = (
    "care_name",
    "care_address",
    "care_tel",
    "org_name",
)


def merge_shelter_details(existing_rows, raw_rows):
    existing = {}

    for row in existing_rows:
        key = str(row.get("care_reg_no") or "").strip()

        if not key or key in existing:
            raise ValueError("INVALID_EXISTING_KEY")

        existing[key] = dict(row)

    details = [
        row
        for raw in raw_rows
        if (row := transform_shelter_detail(raw)) is not None
    ]

    counts = Counter(row["care_reg_no"] for row in details)

    duplicate_ids = {
        key for key, count in counts.items()
        if count > 1
    }

    incoming = {
        row["care_reg_no"]: row
        for row in details
        if row["care_reg_no"] not in duplicate_ids
    }

    merged = []
    conflicts = []
    new_candidates = []

    for key, old in existing.items():
        detail = incoming.get(key)
        result = dict(old)

        if detail is None:
            result["detail_status"] = (
                "duplicate_source"
                if key in duplicate_ids
                else "unmatched"
            )
            merged.append(result)
            continue

        address_conflict = False

        for field in BASE_FIELDS:
            previous = old.get(field)
            current = detail.get(field)

            if field == "care_tel":
                previous = clean_phone(previous)

            if not previous and current:
                result[field] = current

            elif previous and current and previous != current:
                conflicts.append({
                    "care_reg_no": key,
                    "field": field,
                    "existing_value": previous,
                    "incoming_value": current,
                })

                if field == "care_address":
                    address_conflict = True

        for field, value in detail.items():
            if field not in BASE_FIELDS and field != "care_reg_no":
                result[field] = value

        if address_conflict or not result.get("care_address"):
            result["latitude"] = None
            result["longitude"] = None
            result["coordinate_status"] = (
                "address_conflict"
                if address_conflict
                else "address_missing"
            )

        result["detail_status"] = "matched"
        merged.append(result)

    for key, row in incoming.items():
        if key not in existing:
            new_candidates.append(dict(row))

    return {
        "merged": merged,
        "conflicts": conflicts,
        "new_candidates": new_candidates,
        "duplicate_ids": sorted(duplicate_ids),
        "summary": {
            "existing_count": len(existing),
            "matched_count": len(existing.keys() & incoming.keys()),
            "unmatched_count": len(existing.keys() - incoming.keys()),
            "new_candidate_count": len(new_candidates),
            "conflict_count": len(conflicts),
            "duplicate_id_count": len(duplicate_ids),
            "missing_id_count": len(raw_rows) - len(details),
            "output_count": len(merged),
            "deleted_count": 0,
        },
    }
