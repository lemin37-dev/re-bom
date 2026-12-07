import hashlib
import json

from rebom.common.gold_catalog import get_gold_environment
from rebom.storage.gold.shelter_environment import (
    get_shelter_gold_environment,
)
from rebom.storage.gold.shelter_serving import (
    TABLE,
    POLICY_VERSION,
    validate_gold_table,
)
from rebom.storage.cleaning.shelter_coordinate_quality import valid
from rebom.serving.sync.shelter_detail import SHELTER_COLUMNS


GOLD_COLUMNS = (
    *SHELTER_COLUMNS,
    "policy_version",
    "map_displayable",
)

RDS_COLUMNS = (
    *GOLD_COLUMNS,
    "content_hash",
    "silver_snapshot_id",
    "gold_snapshot_id",
)


def validate_snapshot(snapshot_id):
    if type(snapshot_id) is not int or snapshot_id <= 0:
        raise ValueError("INVALID_SNAPSHOT_ID")


def gold_content_hash(row):
    body = {
        field: row.get(field)
        for field in GOLD_COLUMNS
    }

    encoded = json.dumps(
        body,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")

    return hashlib.sha256(encoded).hexdigest()


def project_gold_row(row, gold_snapshot_id):
    validate_snapshot(gold_snapshot_id)
    validate_snapshot(row.get("silver_snapshot_id"))

    if not row.get("care_reg_no"):
        raise ValueError("INVALID_SHELTER_KEY")

    if row.get("policy_version") != POLICY_VERSION:
        raise ValueError("INVALID_POLICY_VERSION")

    displayable = row.get("map_displayable")

    if type(displayable) is not bool:
        raise ValueError("INVALID_MAP_POLICY")

    lat = row.get("serving_latitude")
    lng = row.get("serving_longitude")

    if displayable:
        if (
            row.get("coordinate_status") != "range_valid"
            or lat is None
            or lng is None
            or not valid(lat, lng)
        ):
            raise ValueError("INVALID_SERVING_COORDINATE")
    elif lat is not None or lng is not None:
        raise ValueError("BLOCKED_COORDINATE_EXPOSED")

    candidate = {
        field: row.get(field)
        for field in SHELTER_COLUMNS
    }

    candidate.update({
        "latitude": lat,
        "longitude": lng,
        "policy_version": row["policy_version"],
        "map_displayable": displayable,
        "silver_snapshot_id": row["silver_snapshot_id"],
        "gold_snapshot_id": gold_snapshot_id,
    })

    candidate["content_hash"] = gold_content_hash(candidate)

    return candidate


def prepare_gold_shelter_sync(rows, existing, gold_snapshot_id):
    validate_snapshot(gold_snapshot_id)

    if not rows:
        raise ValueError("EMPTY_GOLD_SNAPSHOT")

    inserts = []
    updates = []
    unchanged = []
    seen = set()

    for row in rows:
        candidate = project_gold_row(row, gold_snapshot_id)
        key = candidate["care_reg_no"]

        if key in seen:
            raise ValueError("DUPLICATE_SHELTER_KEY")

        seen.add(key)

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
        "retained_keys": sorted(set(existing) - seen),
        "deleted_count": 0,
    }


def load_gold_shelter_input(catalog, store, environment="test"):
    config = get_shelter_gold_environment(environment)
    gold_config = get_gold_environment(environment)

    if not store.exists(config.state_key):
        raise RuntimeError("GOLD_STATE_NOT_FOUND")

    state = json.loads(store.get_bytes(config.state_key))

    if state.get("environment") != environment:
        raise RuntimeError("GOLD_ENVIRONMENT_MISMATCH")

    if state.get("policy_version") != POLICY_VERSION:
        raise RuntimeError("GOLD_POLICY_MISMATCH")

    validate_snapshot(state.get("silver_snapshot_id"))
    validate_snapshot(state.get("gold_snapshot_id"))

    if not state.get("silver_run_id") or not state.get("gold_run_id"):
        raise RuntimeError("GOLD_RUN_ID_MISSING")

    table = catalog.load_table(gold_config.table(TABLE))

    validate_gold_table(table, environment)

    snapshot_id = state["gold_snapshot_id"]

    if table.snapshot_by_id(snapshot_id) is None:
        raise RuntimeError("GOLD_SNAPSHOT_NOT_FOUND")

    rows = table.scan(
        snapshot_id=snapshot_id
    ).to_arrow().to_pylist()

    if not rows:
        raise RuntimeError("EMPTY_GOLD_SNAPSHOT")

    return rows, state


class GoldShelterSyncRollback(Exception):
    pass


def sync_gold_shelters(conn, rows, state, *, apply=False):
    from rebom.serving.sync import db

    silver_run_id = state["silver_run_id"]
    silver_snapshot_id = state["silver_snapshot_id"]
    gold_snapshot_id = state["gold_snapshot_id"]

    validate_snapshot(silver_snapshot_id)
    validate_snapshot(gold_snapshot_id)

    pos = db.Position(
        silver_run_id=silver_run_id,
    )

    result = {}

    try:
        with conn.transaction():
            previous_state = db.lock_route(
                conn, "shelter_detail"
            )

            rerun = not db.check_order(
                "shelter_detail", previous_state, pos
            )

            previous_snapshots = conn.execute(
                "SELECT shelter_silver_snapshot_id, "
                "shelter_gold_snapshot_id "
                "FROM sync_state WHERE route = %s",
                ("shelter_detail",),
            ).fetchone()

            if rerun and previous_snapshots != (
                silver_snapshot_id,
                gold_snapshot_id,
            ):
                raise RuntimeError("SHELTER_SYNC_SNAPSHOT_CONFLICT")

            existing = dict(conn.execute(
                "SELECT care_reg_no, content_hash "
                "FROM service_shelter_detail"
            ).fetchall())

            plan = prepare_gold_shelter_sync(
                rows, existing, gold_snapshot_id
            )

            if plan["retained_keys"]:
                raise RuntimeError(
                    "RDS_KEYS_MISSING_FROM_GOLD: "
                    + str(plan["retained_keys"])
                )

            written = db._upsert(
                conn,
                "service_shelter_detail",
                RDS_COLUMNS,
                ("care_reg_no",),
                plan["delta_rows"],
            )

            if written != len(plan["delta_rows"]):
                raise RuntimeError("GOLD_RDS_WRITE_COUNT_MISMATCH")

            actual = dict(conn.execute(
                "SELECT care_reg_no, content_hash "
                "FROM service_shelter_detail"
            ).fetchall())

            expected = {
                row["care_reg_no"]: project_gold_row(
                    row, gold_snapshot_id
                )["content_hash"]
                for row in rows
            }

            if actual != expected:
                raise RuntimeError("GOLD_RDS_CONTENT_MISMATCH")

            columns = ", ".join(GOLD_COLUMNS)
            stored_rows = conn.execute(
                f"SELECT {columns} FROM service_shelter_detail"
            ).fetchall()

            stored_hashes = {
                row["care_reg_no"]: gold_content_hash(row)
                for values in stored_rows
                for row in [dict(zip(GOLD_COLUMNS, values))]
            }

            if stored_hashes != expected:
                raise RuntimeError("GOLD_RDS_STORED_DATA_MISMATCH")

            db.save_route(
                conn, "shelter_detail", pos
            )

            conn.execute(
                "UPDATE sync_state SET "
                "shelter_silver_snapshot_id = %s, "
                "shelter_gold_snapshot_id = %s "
                "WHERE route = %s",
                (
                    silver_snapshot_id,
                    gold_snapshot_id,
                    "shelter_detail",
                ),
            )

            verified_state = conn.execute(
                "SELECT last_silver_run_id, "
                "shelter_silver_snapshot_id, "
                "shelter_gold_snapshot_id "
                "FROM sync_state WHERE route = %s",
                ("shelter_detail",),
            ).fetchone()

            if verified_state != (
                silver_run_id,
                silver_snapshot_id,
                gold_snapshot_id,
            ):
                raise RuntimeError("GOLD_RDS_STATE_MISMATCH")

            result = {
                "stored_content_verified": True,
                "sync_state_verified": True,
                "mode": "APPLY" if apply else "DRY_RUN",
                "silver_run_id": silver_run_id,
                "silver_snapshot_id": silver_snapshot_id,
                "gold_snapshot_id": gold_snapshot_id,
                "gold_run_id": state["gold_run_id"],
                "rerun": rerun,
                "source_count": len(rows),
                "inserted": len(plan["insert_rows"]),
                "updated": len(plan["update_rows"]),
                "unchanged": len(plan["unchanged_keys"]),
                "deleted": 0,
                "prepared_writes": written,
                "verified_count": len(actual),
                "committed": False,
            }

            if not apply:
                raise GoldShelterSyncRollback()

        result["committed"] = True
        return result

    except GoldShelterSyncRollback:
        return result
