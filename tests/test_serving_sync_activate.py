"""activate·versions 명령의 인자·운영 기록 (DB 없이). DB 에서 도는 흐름은 test_serving_sync_db.py."""
import argparse

import pytest

from rebom.serving.sync import cli, db


def test_activate_needs_version_and_by():
    for argv in (["activate"], ["activate", "--version", "text_embedding@4"], ["activate", "--by", "lemin"],
                 ["activate", "--version", "text_embedding", "--by", "lemin"]):
        with pytest.raises(SystemExit):
            cli.parse_args([*argv, "--silver-env", "test"])
    a = cli.parse_args(["activate", "--version", "text_embedding@4", "--by", "lemin", "--gold-env", "prod",
                        "--silver-env", "test"])
    assert (a.version, a.by, a.gold_env, a.dry_run) == ("text_embedding@4", "lemin", "prod", False)


def test_versions_does_not_open_silver(monkeypatch):
    import rebom.storage.silver.environment_config as ec

    monkeypatch.setattr(ec, "get_silver_environment", lambda env: pytest.fail("versions 는 Silver 를 읽지 않는다"))
    a = cli.parse_args(["versions", "--gold-env", "prod", "--silver-env", "prod"])
    assert a.route == "versions" and a.publish_prefix is None


def test_every_activatable_task_has_a_sync_route():
    assert set(cli.ROUTE_OF.values()) <= set(db.ROUTES)
    assert set(cli.VECTOR_TASKS) | set(cli.TAG_TASKS) == set(cli.ROUTE_OF)
    assert "activate" not in db.ROUTES  # sync_state 의 route CHECK 에 없는 값


def test_activate_and_versions_write_no_ops_rows():
    for route in ("activate", "versions"):
        args = argparse.Namespace(dry_run=False, route=route, run_id=None, publish_id="silver_20261203T030000-a",
                                  silver_env="prod")
        assert cli.ops_rows(args, "t0", {"sync": {}}) == ([], [])
