"""dags/after_tagging.py 확인 (12/2). Airflow 가 없으면 import 테스트는 건너뛴다."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from dag_stage import stage_parse

DAGS = Path(__file__).resolve().parents[1] / "dags"
DAG_FILE = DAGS / "after_tagging.py"


def _tree(path: Path = DAG_FILE) -> ast.Module:
    return stage_parse(path.read_text(encoding="utf-8"))


def _dag_kwargs() -> dict[str, ast.expr]:
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("DAG(...) 를 찾지 못했습니다")


def _constants(path: Path = DAG_FILE) -> dict:
    out = {}
    for n in _tree(path).body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            v = n.value
            if isinstance(v, ast.Constant):
                out[n.targets[0].id] = v.value
            elif isinstance(v, ast.IfExp):  # "a" if SILVER_ENV == "test" else "b"
                out[n.targets[0].id] = (v.body if out[v.test.left.id] == v.test.comparators[0].value else v.orelse).value
            elif isinstance(v, ast.Call) and getattr(v.func, "id", None) == "Asset":
                out[n.targets[0].id] = {k.arg: ast.literal_eval(k.value) for k in v.keywords}
    return out


def _outlets(path: Path, task_id: str) -> list[str]:
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Call):
            kw = {k.arg: k.value for k in node.keywords}
            if isinstance(kw.get("task_id"), ast.Constant) and kw["task_id"].value == task_id:
                return [e.id for e in kw["outlets"].elts] if "outlets" in kw else []
    raise AssertionError(task_id)


def _args(e: ast.List) -> list[str]:
    consts = _constants()
    return [consts[x.id] if isinstance(x, ast.Name) else x.value for x in e.elts]


def _tasks() -> dict[str, list[str]]:
    """task_id → 파드 인자 (sync_pod 는 [경로, --silver-env, ..])."""
    out = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "embed_pod":
            kw = {k.arg: k.value for k in node.keywords}
            if "task_id" in kw:  # sync_pod 안의 embed_pod(...) 호출은 위치 인자라 건너뜀
                out[kw["task_id"].value] = _args(kw["arguments"])
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "sync_pod":
            consts = _constants()
            out[node.args[0].value] = [node.args[2].value, "--silver-env", consts["SILVER_ENV"],
                                       "--gold-env", consts["GOLD_ENV"]]
    return out


def test_runs_when_both_taggings_finish():
    kw = _dag_kwargs()
    assert ast.literal_eval(kw["dag_id"]) == "after_tagging"
    sched = kw["schedule"]  # 사진·글 태깅이 둘 다 끝나야 (AssetAll). 카드에 두 태그가 다 들어간다
    assert isinstance(sched, ast.BinOp) and isinstance(sched.op, ast.BitAnd)
    assert {sched.left.id, sched.right.id} == {"PHOTO_TAGS_ASSET", "TEXT_TAGS_ASSET"}
    assert ast.literal_eval(kw["catchup"]) is False
    assert ast.literal_eval(kw["max_active_runs"]) == 1


@pytest.mark.parametrize("dag_file,task_id,const", [
    ("photo_tags.py", "tag_photos", "PHOTO_TAGS_ASSET"),
    ("text_tags.py", "tag_texts", "TEXT_TAGS_ASSET"),
])
def test_assets_match_tagging_outlets(dag_file, task_id, const):
    """태깅 task 의 outlets 와 이 DAG 의 schedule 이 같은 이름·주소다 (다르면 영영 안 돈다)."""
    assert _outlets(DAGS / dag_file, task_id) == [const]
    assert _constants(DAGS / dag_file)[const] == _constants()[const]


def test_text_embedding_reads_latest_ready_publication():
    args = _tasks()["embed_text"]
    rescue = _constants(DAGS / "rescue_ingest.py")
    assert args[0] == "embed-text" and "--write" in args
    assert args[args.index("--publish-id") + 1] == "latest"
    assert args[args.index("--publish-bucket") + 1] == rescue["DATA_BUCKET"]
    assert args[args.index("--publish-prefix") + 1] == rescue["SILVER_PUBLISH_PREFIX"] == "silver/rescue/publish"
    assert args[args.index("--version") + 1] == "text_embedding@7"
    assert int(args[args.index("--limit") + 1]) >= 1000
    for option in ("--gold-env", "--silver-env"):
        assert args[args.index(option) + 1] == "prod"


def test_embed_text_args_parse_with_cli(monkeypatch):
    """DAG 가 넘기는 인자를 실제 embed-text CLI 가 받는지 (처리 함수는 바꿔 끼움)."""
    from rebom.embedding import cli

    seen = []
    monkeypatch.setattr(cli, "embed_text", lambda a: seen.append(a) or 0)
    assert cli.main(_tasks()["embed_text"]) == 0
    (a,) = seen
    assert a.publish_id == "latest" and a.write and a.limit == 5000 and a.silver_as_of is None


def test_sync_routes_use_latest_publish_and_order():
    tasks = _tasks()
    assert tasks["sync_tag"][0] == "tag" and tasks["sync_text_vector"][0] == "text_vector"
    for t in ("sync_tag", "sync_text_vector"):
        assert "--publish-id" not in tasks[t]  # 가장 큰 순번의 READY 발행 (embed-text latest 와 같은 규칙)
        assert tasks[t][2] == tasks[t][4] == "prod"
    src = DAG_FILE.read_text(encoding="utf-8")
    assert 'cmds=["python", "-m", "rebom.serving.sync"]' in src
    assert "[rds_sync_enabled, embed_text] >> sync_tag" in src  # 태깅 → 글 임베딩 → RDS (12/3)
    assert "[rds_sync_enabled, embed_text] >> sync_text_vector" in src
    assert "rds_sync_enabled >> embed_text" not in src  # RDS 스위치가 꺼져도 Gold 글 임베딩은 돈다


def test_sync_args_parse_with_sync_cli(monkeypatch):
    from rebom.serving.sync import cli

    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")  # DAG 가 파드에 주는 값
    for t, args in _tasks().items():
        if t.startswith("sync_"):
            a = cli.parse_args(args)
            assert a.publish_id is None and a.silver_env == a.gold_env == "prod"


def test_pods_open_silver_prod_and_label_usage():
    src = DAG_FILE.read_text(encoding="utf-8")
    assert '"REBOM_SILVER_PROD_ENABLED": SILVER_PROD_ENABLED' in src and _constants()["SILVER_PROD_ENABLED"] == "1"
    assert '"REBOM_USAGE_TAG": f"rebom-embed:airflow:{task_id}"' in src
    assert _constants()["GEMINI_SECRET_ID"] == _constants(DAGS / "rescue_ingest.py")["GEMINI_SECRET_ID"]
    assert 'Variable.get("rebom_rds_sync_enabled", default="false")' in src


def test_dag_only_calls_no_rebom_logic():
    for node in ast.walk(_tree()):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("rebom")
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("rebom") for a in node.names)


def test_dag_imports_with_airflow():
    pytest.importorskip("airflow")
    pytest.importorskip("airflow.providers.cncf.kubernetes")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAG_FILE), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    assert bag.get_dag("after_tagging") is not None


def test_no_immediate_failure_callback():
    """작업 실패는 출근 요약(daily_alert)이 Airflow API 로 모아 알린다 (12/3)."""
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "on_failure_callback" not in src and "SlackWebhookNotifier" not in src


def test_ops_summary_runs_last_for_gold_stages(monkeypatch):
    """rescue_ingest 끝 요약은 글 임베딩·태깅보다 먼저 돈다. 여기서 같은 발행의 Gold 단계를 덧붙인다(12/8)."""
    from rebom.common import ops_summary

    args = _tasks()["write_ops_summary"]
    assert args[:4] == ["--run-id", "latest", "--gold-only", "--env"]
    assert args[args.index("--publish-prefix") + 1] == _constants(DAGS / "rescue_ingest.py")["SILVER_PUBLISH_PREFIX"]
    assert args[args.index("--gold-env") + 1] == args[args.index("--env") + 1] == "prod"
    src = DAG_FILE.read_text(encoding="utf-8")
    assert 'cmds=["python", "-m", "rebom.common.ops_summary"]' in src
    assert "embed_text >> write_ops_summary" in src  # RDS 스위치(ShortCircuit) 뒤가 아니라 꺼진 날에도 돈다
    assert "sync_tag >> write_ops_summary" not in src and "rds_sync_enabled >> write_ops_summary" not in src
    block = src[src.index('task_id="write_ops_summary"'):]
    assert 'trigger_rule="all_done"' in block[:600]
    # 인자를 실제 CLI 가 받는지 (발행이 없으면 아무것도 쓰지 않고 0)
    monkeypatch.setattr(ops_summary, "s3_client", lambda profile=None: type(
        "S3", (), {"get_paginator": lambda self, n: type("P", (), {"paginate": lambda self, **k: iter([{}])})()})())
    assert ops_summary.main([*args, "--dry-run"]) == 0
