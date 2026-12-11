from collections import Counter

from rebom.ingestion.rescue_api import call, explain_error, real_items

SHELTER_URL = (
    "https://apis.data.go.kr/1543061/"
    "animalShelterSrvc_v2/shelterInfo_v2"
)


def collect_shelters(fetch=call, page_size=100, max_pages=100):
    if page_size < 1 or max_pages < 1:
        raise ValueError("INVALID_PAGE_CONFIG")

    rows = []
    totals = set()
    pages_requested = 0
    exhausted = False

    for page in range(1, max_pages + 1):
        result = fetch(
            {"pageNo": page, "numOfRows": page_size},
            url=SHELTER_URL,
        )

        pages_requested += 1

        if not result.ok:
            raise RuntimeError(explain_error(result))

        if result.total_count is not None:
            totals.add(result.total_count)

        items = real_items(result.items)
        rows.extend(items)

        if not items:
            exhausted = True
            break

    ids = Counter(
        str(row.get("careRegNo") or "").strip()
        for row in rows
    )

    missing_ids = ids.get("", 0)
    duplicate_ids = sum(
        count - 1
        for key, count in ids.items()
        if key and count > 1
    )

    reported_total = next(iter(totals)) if len(totals) == 1 else None

    complete = (
        exhausted
        and reported_total is not None
        and reported_total == len(rows)
        and missing_ids == 0
        and duplicate_ids == 0
    )

    manifest = {
        "reported_total": reported_total,
        "reported_totals": sorted(totals),
        "received_count": len(rows),
        "unique_id_count": len(ids) - int("" in ids),
        "missing_id_count": missing_ids,
        "duplicate_id_count": duplicate_ids,
        "pages_requested": pages_requested,
        "pagination_exhausted": exhausted,
        "collection_status": "COMPLETE" if complete else "PARTIAL",
        "allow_delete": False,
    }

    return rows, manifest
