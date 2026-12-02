import hashlib
import json

from rebom.storage.silver.shelter_detail_incremental import (
    BASE_FIELDS,
    DETAIL_FIELDS,
)


SHELTER_COLUMNS = (
    "care_reg_no",
    *BASE_FIELDS,
    *DETAIL_FIELDS,
)


def content_hash(row):
    body = {
        field: row.get(field)
        for field in SHELTER_COLUMNS
    }

    encoded = json.dumps(
        body,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")

    return hashlib.sha256(encoded).hexdigest()


def prepare_shelter_sync(rows, existing, snapshot_id):
    if not isinstance(snapshot_id, int) or snapshot_id <= 0:
        raise ValueError("INVALID_SHELTER_SNAPSHOT")

    inserts = []
    updates = []
    unchanged = []
    seen = set()

    for row in rows:
        key = row.get("care_reg_no")

        if not key or key in seen:
            raise ValueError("INVALID_SHELTER_KEY")

        seen.add(key)

        candidate = {
            field: row.get(field)
            for field in SHELTER_COLUMNS
        }

        candidate["content_hash"] = content_hash(candidate)
        candidate["silver_snapshot_id"] = snapshot_id

        previous_hash = existing.get(key)

        if previous_hash is None:
            inserts.append(candidate)

        elif previous_hash != candidate["content_hash"]:
            updates.append(candidate)

        else:
            unchanged.append(key)

    return {
        "insert_rows": inserts,
        "update_rows": updates,
        "delta_rows": inserts + updates,
        "unchanged_keys": unchanged,
        "deleted_count": 0,
    }


def existing_shelter_details(conn):
    rows = conn.execute(
        "SELECT care_reg_no, content_hash "
        "FROM service_shelter_detail"
    )

    return {row[0]: row[1] for row in rows}


def upsert_shelter_details(conn, rows):
    from rebom.serving.sync import db

    columns = (
        *SHELTER_COLUMNS,
        "content_hash",
        "silver_snapshot_id",
    )

    return db._upsert(
        conn,
        "service_shelter_detail",
        columns,
        ("care_reg_no",),
        rows,
    )


class ShelterSyncRollback(Exception):
    pass


def sync_shelter_details(conn, rows, snapshot_id, run_id, *, apply=False):
    from rebom.serving.sync import db

    pos = db.Position(silver_run_id=run_id)
    result = {}

    try:
        with conn.transaction():
            state = db.lock_route(conn, "shelter_detail")

            rerun = not db.check_order(
                "shelter_detail", state, pos
            )

            existing = existing_shelter_details(conn)

            plan = prepare_shelter_sync(
                rows, existing, snapshot_id
            )

            written = upsert_shelter_details(
                conn, plan["delta_rows"]
            )

            if written != len(plan["delta_rows"]):
                raise RuntimeError("SHELTER_WRITE_COUNT_MISMATCH")

            db.save_route(conn, "shelter_detail", pos)

            result = {
                "run_id": run_id,
                "snapshot_id": snapshot_id,
                "rerun": rerun,
                "source_count": len(rows),
                "inserted": len(plan["insert_rows"]),
                "updated": len(plan["update_rows"]),
                "unchanged": len(plan["unchanged_keys"]),
                "deleted": 0,
                "prepared_writes": written,
                "committed": False,
            }

            if not apply:
                raise ShelterSyncRollback()

        result["committed"] = True
        return result

    except ShelterSyncRollback:
        return result


def load_shelter_sync_input(catalog, store):
    import json

    from rebom.storage.silver.shelter_detail_state import STATE_KEY
    from rebom.storage.silver.shelter_detail_apply import (
        TEST_TABLE,
        validate_detail_table,
    )
    from rebom.serving.sync import inputs

    if not store.exists(STATE_KEY):
        raise RuntimeError("SHELTER_STATE_NOT_FOUND")

    state = json.loads(store.get_bytes(STATE_KEY))

    run_id = state["last_successful_run_id"]
    snapshot_id = state["snapshot_id"]

    table = catalog.load_table(TEST_TABLE)

    validate_detail_table(table)

    rows = inputs.scan(
        catalog,
        TEST_TABLE,
        snapshot_id=snapshot_id,
        fields=SHELTER_COLUMNS,
    )

    if not rows:
        raise RuntimeError("EMPTY_SHELTER_SNAPSHOT")

    return rows, snapshot_id, run_id
