"""Exercise the publication command's XCom handoff without AWS."""

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("mode", ["new", "reuse", "blocked", "save_failed", "stale", "state_missing", "state_invalid", "state_denied"])
def test_only_confirmed_publication_writes_xcom(mode, tmp_path, monkeypatch):
    pytest.importorskip("pyiceberg")
    from botocore.exceptions import ClientError
    from rebom.storage.silver import photo_snapshot

    path = Path(__file__).resolve().parents[2] / "scripts/storage/rebom_publish_silver_gold.py"
    spec = importlib.util.spec_from_file_location("silver_publish_cli", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    config = cli.get_silver_environment("test")

    output = tmp_path / "xcom" / "return.json"
    run_id = "20261125T030005-5c7541"
    publish_id = f"silver_{run_id}"
    record = {
        "publish_id": publish_id, "bronze_run_id": run_id, "notice_run_id": run_id,
        "photo_run_id": "photo-run", "notice_table": config.notice_table, "photo_table": config.image_table,
        "status": "READY", "notice_snapshot_id": 11, "photo_snapshot_id": 22,
        "published_at": "2026-11-25T03:30:00+09:00",
    }
    objects = {
        f"{config.photo_journal_prefix}/photo-run.json": {
            "run_id": "photo-run", "manifest_key": "photo-manifest", "manifest_status": "ok",
            "processing_status": "APPLIED", "needs_review": False, "failed_count": 0,
            "snapshot_checksum": "test-checksum", "current_snapshot_id": 22,
        },
        "photo-manifest": {"status": "ok", "run_id": "photo-run", "failed": []},
        f"bronze/rescue/raw/dt=2026-11-25/run_id={run_id}/manifest.json": {
            "run_id": run_id, "status": "ok", "fetched_at": "2026-11-25T03:00:05+09:00",
        },
    }
    if mode != "state_missing":
        objects["state/rescue_state.json"] = {
            "last_run_id": (
                "20261126T030005-abcdef"
                if mode in {"stale", "reuse"}
                else run_id
            )
        }

    if mode == "state_invalid":
        objects["state/rescue_state.json"] = {}

    if mode == "reuse":
        objects[f"{config.publish_prefix}/{publish_id}.json"] = record

    def get_object(*, Bucket, Key):
        if mode == "state_denied" and Key == "state/rescue_state.json":
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
        if Key not in objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(json.dumps(objects[Key]).encode())}

    s3 = SimpleNamespace(get_object=get_object)
    snapshot = SimpleNamespace(snapshot_id=22)
    table = SimpleNamespace(
        snapshot_by_id=lambda _: snapshot,
        scan=lambda **_: SimpleNamespace(to_arrow=lambda: SimpleNamespace(to_pylist=lambda: [])),
        metadata=SimpleNamespace(snapshots=[snapshot]),
    )
    monkeypatch.setattr(cli.boto3, "Session", lambda **_: SimpleNamespace(client=lambda _: s3))
    monkeypatch.setattr(cli, "get_aws_catalog", lambda: SimpleNamespace(load_table=lambda _: table))
    monkeypatch.setattr(cli, "find_completed_notice_snapshot_id", lambda *_: 11)
    monkeypatch.setattr(cli, "verify_photo_bronze_run", lambda *_: mode != "blocked")
    monkeypatch.setattr(photo_snapshot, "load_photo_snapshot",
                        lambda *_: {"checksum": "test-checksum", "rows": {}})
    reserved = []

    def reserve(*_):
        reserved.append(True)
        return 2

    monkeypatch.setattr(cli, "reserve_publish_seq", reserve)
    saved = []

    def save(_s3, _bucket, _prefix, publication):
        assert not output.exists()
        if mode == "save_failed":
            raise RuntimeError("save failed")
        saved.append(publication["publish_id"])
        return "CREATED"

    monkeypatch.setattr(cli, "save_publish_record_s3", save)
    monkeypatch.setattr(sys, "argv", [
        str(path), "--bronze-run-id", run_id, "--photo-run-id", "photo-run",
        "--environment", "test",
        "--pod-auth", "--publish", "--publish-output", str(output),
    ])

    if mode == "blocked":
        with pytest.raises(SystemExit) as error:
            cli.main()
        assert error.value.code == 2
    elif mode == "stale":
        with pytest.raises(RuntimeError, match="STALE_BRONZE_RUN"):
            cli.main()
    elif mode == "state_invalid":
        with pytest.raises(RuntimeError, match="INVALID_LATEST_BRONZE_RUN_ID"):
            cli.main()
    elif mode in {"state_missing", "state_denied"}:
        with pytest.raises(ClientError) as error:
            cli.main()
        expected = "NoSuchKey" if mode == "state_missing" else "AccessDenied"
        assert error.value.response["Error"]["Code"] == expected
    elif mode == "save_failed":
        with pytest.raises(RuntimeError, match="save failed"):
            cli.main()
    else:
        cli.main()
        assert json.loads(output.read_text(encoding="utf-8")) == {"publish_id": publish_id}

    assert reserved == ([True] if mode in {"new", "save_failed"} else [])
    assert saved == ([publish_id] if mode == "new" else [])
    assert output.exists() == (mode in {"new", "reuse"})

@pytest.mark.parametrize("mode,error", [
    ("valid", None),
    ("old_run", "ALREADY_MIGRATED_RUN"),
    ("stale_run", "STALE_CUTOVER_RUN"),
    ("old_photo", "ALREADY_MIGRATED_RUN"),
    ("old_seq", "INVALID_CUTOVER_PUBLISH_SEQ"),
    ("missing_seq", "INVALID_CUTOVER_PUBLISH_SEQ"),
    ("wrong_location", "PUBLISH_TABLE_LOCATION_MISMATCH"),
    ("missing_snapshot", "PUBLISH_REUSE_SNAPSHOT_MISSING"),
    ("sequence_mismatch", "PUBLISH_REUSE_SEQUENCE_MISMATCH"),
])
def test_prod_ready_reuse_guard(mode, error, tmp_path, monkeypatch):
    from dataclasses import replace
    from rebom.storage.silver.environment_config import PROD
    from rebom.storage.silver import cutover_guard

    path = Path(__file__).resolve().parents[2] / "scripts/storage/rebom_publish_silver_gold.py"
    spec = importlib.util.spec_from_file_location("prod_publish_cli", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)

    config = replace(
        PROD,
        migration_record_key="silver/rescue/migration/migration-test/completed.json",
    )

    baseline = {
        "bronze_run_id": "20261201T030013-a7fbd2",
        "photo_run_id": "20261201T030653-96ce32",
        "previous_publish_seq": 8,
    }

    run_id = "20261202T030013-a7fbd2"
    photo_run_id = "20261202T030653-96ce32"

    if mode == "old_run":
        run_id = baseline["bronze_run_id"]

    if mode == "stale_run":
        run_id = "20261130T030013-a7fbd2"

    if mode == "old_photo":
        photo_run_id = baseline["photo_run_id"]

    publish_id = f"silver_{run_id}"
    output = tmp_path / "return.json"

    record = {
        "publish_id": publish_id,
        "bronze_run_id": run_id,
        "notice_run_id": run_id,
        "photo_run_id": photo_run_id,
        "notice_table": config.notice_table,
        "photo_table": config.image_table,
        "status": "READY",
        "notice_snapshot_id": 11,
        "photo_snapshot_id": 22,
        "published_at": "2026-12-02T03:30:00+09:00",
        "publish_seq": 8 if mode == "old_seq" else 9,
    }

    if mode == "missing_seq":
        del record["publish_seq"]

    reads = []

    def get_object(*, Bucket, Key):
        reads.append(Key)
        sequence_base = f"{config.publish_prefix}/_sequence"

        if Key == f"{config.publish_prefix}/{publish_id}.json":
            value = record
        elif Key in {
            f"{sequence_base}/by_id/{publish_id}.json",
            f"{sequence_base}/slots/{9:020d}.json",
        }:
            value = {
                "publish_id": publish_id,
                "publish_seq": 9,
            }

            if mode == "sequence_mismatch":
                value["publish_seq"] = 10
        else:
            pytest.fail(f"Unexpected S3 key: {Key}")

        return {"Body": io.BytesIO(json.dumps(value).encode())}

    s3 = SimpleNamespace(get_object=get_object)

    def load_table(name):
        location = config.table_location(name)

        if mode == "wrong_location":
            location = "s3://wrong-bucket/test"

        return SimpleNamespace(
            refresh=lambda: None,
            location=lambda: location,
            snapshot_by_id=lambda sid: (
                None if mode == "missing_snapshot"
                else SimpleNamespace(snapshot_id=sid)
            ),
        )

    def unexpected_write(*args, **kwargs):
        pytest.fail("READY reuse must not write")

    monkeypatch.setattr(cli, "get_silver_environment", lambda _: config)
    monkeypatch.setattr(
        cutover_guard, "load_cutover_baseline",
        lambda *_: baseline,
    )
    monkeypatch.setattr(
        cli.boto3, "Session",
        lambda **_: SimpleNamespace(client=lambda _: s3),
    )
    monkeypatch.setattr(
        cli, "get_aws_catalog",
        lambda **_: SimpleNamespace(load_table=load_table),
    )
    monkeypatch.setattr(cli, "reserve_publish_seq", unexpected_write)
    monkeypatch.setattr(cli, "save_publish_record_s3", unexpected_write)

    monkeypatch.setattr(sys, "argv", [
        str(path),
        "--bronze-run-id", run_id,
        "--photo-run-id", photo_run_id,
        "--environment", "prod",
        "--pod-auth",
        "--publish",
        "--publish-output", str(output),
    ])

    if error:
        with pytest.raises(RuntimeError, match=error):
            cli.main()

        assert not output.exists()

        if mode in {"old_run", "stale_run", "old_photo"}:
            assert reads == []
    else:
        cli.main()
        assert json.loads(output.read_text(encoding="utf-8")) == {
            "publish_id": publish_id
        }


def test_prod_new_publication_sequence(tmp_path, monkeypatch):
    mode = 'new'
    pytest.importorskip("pyiceberg")
    from botocore.exceptions import ClientError
    from rebom.storage.silver import photo_snapshot

    path = Path(__file__).resolve().parents[2] / "scripts/storage/rebom_publish_silver_gold.py"
    spec = importlib.util.spec_from_file_location("silver_publish_cli", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    from dataclasses import replace
    from rebom.storage.silver.environment_config import PROD
    from rebom.storage.silver import cutover_guard

    config = replace(
        PROD,
        migration_record_key="silver/rescue/migration/migration-test/completed.json",
    )

    monkeypatch.setattr(cli, "get_silver_environment", lambda _: config)
    monkeypatch.setattr(
        cutover_guard, "load_cutover_baseline",
        lambda *_: {
            "bronze_run_id": "20261201T030013-a7fbd2",
            "photo_run_id": "20261201T030653-96ce32",
            "previous_publish_seq": 8,
        },
    )

    output = tmp_path / "xcom" / "return.json"
    run_id = "20261202T030005-5c7541"
    publish_id = f"silver_{run_id}"
    record = {
        "publish_id": publish_id, "bronze_run_id": run_id, "notice_run_id": run_id,
        "photo_run_id": "20261202T030653-96ce32", "notice_table": config.notice_table, "photo_table": config.image_table,
        "status": "READY", "notice_snapshot_id": 11, "photo_snapshot_id": 22,
        "published_at": "2026-12-02T03:30:00+09:00",
    }
    objects = {
        f"{config.photo_journal_prefix}/20261202T030653-96ce32.json": {
            "run_id": "20261202T030653-96ce32", "manifest_key": "photo-manifest", "manifest_status": "ok",
            "processing_status": "APPLIED", "needs_review": False, "failed_count": 0,
            "snapshot_checksum": "test-checksum", "current_snapshot_id": 22,
        },
        "photo-manifest": {"status": "ok", "run_id": "20261202T030653-96ce32", "failed": []},
        f"bronze/rescue/raw/dt=2026-12-02/run_id={run_id}/manifest.json": {
            "run_id": run_id, "status": "ok", "fetched_at": "2026-12-02T03:00:05+09:00",
        },
    }
    if mode != "state_missing":
        objects["state/rescue_state.json"] = {
            "last_run_id": (
                "20261126T030005-abcdef"
                if mode in {"stale", "reuse"}
                else run_id
            )
        }

    if mode == "state_invalid":
        objects["state/rescue_state.json"] = {}

    if mode == "reuse":
        objects[f"{config.publish_prefix}/{publish_id}.json"] = record

    def get_object(*, Bucket, Key):
        if mode == "state_denied" and Key == "state/rescue_state.json":
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
        if Key not in objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(json.dumps(objects[Key]).encode())}

    s3 = SimpleNamespace(get_object=get_object)
    snapshot = SimpleNamespace(snapshot_id=22)
    table = SimpleNamespace(
        snapshot_by_id=lambda _: snapshot,
        scan=lambda **_: SimpleNamespace(to_arrow=lambda: SimpleNamespace(to_pylist=lambda: [])),
        metadata=SimpleNamespace(snapshots=[snapshot]),
    )
    monkeypatch.setattr(cli.boto3, "Session", lambda **_: SimpleNamespace(client=lambda _: s3))
    def load_table(name):
        return SimpleNamespace(
            refresh=lambda: None,
            location=lambda: config.table_location(name),
            snapshot_by_id=table.snapshot_by_id,
            scan=table.scan,
            metadata=table.metadata,
        )

    monkeypatch.setattr(
        cli, "get_aws_catalog",
        lambda: SimpleNamespace(load_table=load_table),
    )
    monkeypatch.setattr(cli, "find_completed_notice_snapshot_id", lambda *_: 11)
    monkeypatch.setattr(cli, "verify_photo_bronze_run", lambda *_: mode != "blocked")
    monkeypatch.setattr(photo_snapshot, "load_photo_snapshot",
                        lambda *_: {"checksum": "test-checksum", "rows": {}})
    reserved = []

    def reserve(*_, **kwargs):
        assert kwargs == {"sequence_floor": 8}
        reserved.append(True)
        return 9

    monkeypatch.setattr(cli, "reserve_publish_seq", reserve)
    saved = []

    def save(_s3, _bucket, _prefix, publication):
        assert not output.exists()
        assert publication["publish_seq"] == 9
        if mode == "save_failed":
            raise RuntimeError("save failed")
        saved.append(publication["publish_id"])
        return "CREATED"

    monkeypatch.setattr(cli, "save_publish_record_s3", save)
    monkeypatch.setattr(sys, "argv", [
        str(path), "--bronze-run-id", run_id, "--photo-run-id", "20261202T030653-96ce32",
        "--environment", "prod",
        "--pod-auth", "--publish", "--publish-output", str(output),
    ])

    if mode == "blocked":
        with pytest.raises(SystemExit) as error:
            cli.main()
        assert error.value.code == 2
    elif mode == "stale":
        with pytest.raises(RuntimeError, match="STALE_BRONZE_RUN"):
            cli.main()
    elif mode == "state_invalid":
        with pytest.raises(RuntimeError, match="INVALID_LATEST_BRONZE_RUN_ID"):
            cli.main()
    elif mode in {"state_missing", "state_denied"}:
        with pytest.raises(ClientError) as error:
            cli.main()
        expected = "NoSuchKey" if mode == "state_missing" else "AccessDenied"
        assert error.value.response["Error"]["Code"] == expected
    elif mode == "save_failed":
        with pytest.raises(RuntimeError, match="save failed"):
            cli.main()
    else:
        cli.main()
        assert json.loads(output.read_text(encoding="utf-8")) == {"publish_id": publish_id}

    assert reserved == ([True] if mode in {"new", "save_failed"} else [])
    assert saved == ([publish_id] if mode == "new" else [])
    assert output.exists() == (mode in {"new", "reuse"})
