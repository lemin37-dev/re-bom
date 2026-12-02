"""dags/text_tags.py 확인. Airflow 가 없으면 import 테스트는 건너뛴다."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

DAG_FILE = Path(__file__).resolve().parents[1] / "dags" / "text_tags.py"


def _tree() -> ast.Module:
    return ast.parse(DAG_FILE.read_text(encoding="utf-8"))


def _dag_kwargs() -> dict[str, ast.expr]:
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("DAG(...) 를 찾지 못했습니다")


def _constants() -> dict:
    """DAG 파일 맨 위의 상수. 리스트 안의 상수 이름(RUN_ID 등)은 값으로 바꾼다."""
    out: dict = {}

    def value(e):
        if isinstance(e, ast.Name):
            return out[e.id]
        if isinstance(e, ast.Starred):
            return out[e.value.id]
        if isinstance(e, ast.List):
            items = []
            for x in e.elts:
                items += value(x) if isinstance(x, ast.Starred) else [value(x)]
            return items
        return ast.literal_eval(e)

    for node in _tree().body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = value(node.value)
            except (ValueError, KeyError):
                pass
    out["_value"] = value
    return out


def _tasks() -> dict[str, list[str]]:
    consts = _constants()
    tasks = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tag_task":
            kw = {k.arg: k.value for k in node.keywords}
            tasks[ast.literal_eval(kw["task_id"])] = consts["_value"](kw["arguments"])
    return tasks


def _params() -> dict:
    kw = _dag_kwargs()
    consts = _constants()
    out = {}
    for k, v in zip(kw["params"].keys, kw["params"].values):
        default = v.args[0]
        out[ast.literal_eval(k)] = consts[default.id] if isinstance(default, ast.Name) else ast.literal_eval(default)
    return out


def test_runs_after_silver_publish_and_single_run():
    kw = _dag_kwargs()
    assert ast.literal_eval(kw["dag_id"]) == "text_tags"
    sched = kw["schedule"]  # rescue_ingest 의 Silver 발행 Asset 으로 돈다 (12/1 자동 연결)
    assert isinstance(sched, ast.List) and [e.id for e in sched.elts] == ["SILVER_PUBLISH_ASSET"]
    assert ast.literal_eval(kw["catchup"]) is False
    assert ast.literal_eval(kw["max_active_runs"]) == 1  # 전체·버전 변경과 증분이 겹치지 않게


def test_paid_task_is_not_retried():
    kw = _dag_kwargs()
    default_args = {ast.literal_eval(k): v for k, v in zip(kw["default_args"].keys, kw["default_args"].values)}
    assert ast.literal_eval(default_args["retries"]) == 0


def test_params_defaults():
    """기본 실행 = 현재 Silver(매일 증분, 12/1 자동 연결) · 등록 버전 @1 · 상한 2000."""
    from rebom.tagging import run_text_tags

    p = _params()
    assert p["silver_as_of"] == ""
    assert p["max_texts"] == 2000 and p["concurrency"] == 8
    assert run_text_tags.registered_versions([p["versions"]]) == run_text_tags.REGISTERED


def test_select_then_run_with_same_run_id():
    tasks = _tasks()
    assert tasks["select_texts"][0] == "select" and tasks["tag_texts"][0] == "run"
    for args in tasks.values():
        assert args[args.index("--run-id") + 1] == "{{ run_id }}"
        assert args[args.index("--gold-env") + 1] == "prod"  # 12/1 prod 전환
        assert args[args.index("--silver-env") + 1] == "prod"
    select, run = tasks["select_texts"], tasks["tag_texts"]
    assert select[select.index("--version") + 1] == "{{ params.versions }}"
    assert select[select.index("--silver-as-of") + 1] == "{{ params.silver_as_of }}"
    assert select[select.index("--species") + 1] == "417000,422400,429900"  # MVP v0.1 적재와 같은 축종
    assert "--version" not in run  # run 은 대상 목록의 버전을 쓴다
    assert run[run.index("--max-texts") + 1] == "{{ params.max_texts }}"
    assert run[run.index("--concurrency") + 1] == "{{ params.concurrency }}"
    assert "select_texts >> tag_texts" in DAG_FILE.read_text(encoding="utf-8")


def test_arguments_parse_with_run_text_tags_cli():
    """DAG 가 넘기는 인자를 실제 CLI 가 받는지 (템플릿 자리는 기본값으로 채움)."""
    from rebom.tagging import run_text_tags

    p = _params()
    fill = {"{{ run_id }}": "manual__x", **{f"{{{{ params.{k} }}}}": str(v) for k, v in p.items()}}
    seen = []
    orig_select, orig_run = run_text_tags.cmd_select, run_text_tags.cmd_run
    try:
        run_text_tags.cmd_select = run_text_tags.cmd_run = lambda args: seen.append(args) or 0
        for args in _tasks().values():
            assert run_text_tags.main([fill.get(a, a) for a in args]) == 0
    finally:
        run_text_tags.cmd_select, run_text_tags.cmd_run = orig_select, orig_run
    select, run = seen
    assert run_text_tags.registered_versions(select.version) == run_text_tags.REGISTERED
    assert not select.silver_as_of and run.max_texts == 2000 and run.concurrency == 8


def test_image_secret_and_namespace():
    consts = _constants()
    assert consts["TAG_IMAGE"].endswith("/rebom/tag-jev:develop")
    text = DAG_FILE.read_text(encoding="utf-8")
    assert 'name="rebom-tag-jev-prod"' in text and 'namespace="rebom-tag-jev"' in text
    assert 'service_account_name="rebom-tag-jev"' in text
    assert "sk-or-" not in text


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
    dag = bag.get_dag("text_tags")
    assert dag is not None and dag.max_active_runs == 1


def test_asset_matches_rescue_ingest_publish_outlet():
    """이 DAG 의 Asset 은 rescue_ingest 의 silver_gold_publish outlets 와 같은 이름·주소다 (다르면 영영 안 돈다)."""
    def asset_of(tree, target):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == target:
                return {k.arg: ast.literal_eval(k.value) for k in node.value.keywords}
        raise AssertionError(target)

    rescue = ast.parse((DAG_FILE.parent / "rescue_ingest.py").read_text(encoding="utf-8"))
    consts = {n.targets[0].id: n.value.value for n in rescue.body
              if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and hasattr(n.targets[0], "id")}
    assert asset_of(_tree(), "SILVER_PUBLISH_ASSET") == {
        "name": consts["SILVER_PUBLISH_ASSET_NAME"], "uri": consts["SILVER_PUBLISH_ASSET_URI"]}
    src = (DAG_FILE.parent / "rescue_ingest.py").read_text(encoding="utf-8")
    assert "outlets=[Asset(name=SILVER_PUBLISH_ASSET_NAME, uri=SILVER_PUBLISH_ASSET_URI)]" in src


# ───────── 실패 알림 (Slack, 12/2) ─────────

def _notifier() -> dict[str, ast.expr]:
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "SlackWebhookNotifier":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("SlackWebhookNotifier(...) 가 없습니다")


def test_failure_callback_covers_every_task():
    """태깅이 실패하면 after_tagging 이 '실패'가 아니라 '안 돎'이 되어 알림이 없으므로, 이 DAG 가 직접 알린다."""
    d = _dag_kwargs()["default_args"]
    default_args = {ast.literal_eval(k): v for k, v in zip(d.keys, d.values)}
    assert default_args["on_failure_callback"].id == "FAILURE_CALLBACKS"
    overrides = [n.arg for n in ast.walk(_tree()) if isinstance(n, ast.keyword) and n.arg == "on_failure_callback"]
    assert overrides == []  # 작업이 따로 덮어쓰면 그 작업만 알림이 빠진다
    assert "on_retry_callback" not in default_args


def test_failure_message_says_rds_not_updated():
    kw = _notifier()
    assert ast.literal_eval(kw["slack_webhook_conn_id"]) == "slack_rebom_alerts"  # rescue_ingest·after_tagging 과 같은 연결
    text = ast.literal_eval(kw["text"])
    assert "{{ ti.task_id }}" in text and "{{ run_id }}" in text
    assert "after_tagging" in text and "RDS" in text
    assert ast.literal_eval(kw["timeout"]) <= 30


@pytest.mark.parametrize("broken", [None, "import", "create"])
def test_dag_loads_even_if_alert_is_broken(monkeypatch, broken):
    """알림을 불러오거나 만들지 못해도 DAG 는 읽히고 실패 알림만 꺼진다. 가짜 airflow 로 파일을 실제로 실행한다."""
    import sys
    import types
    from unittest.mock import MagicMock

    for name in [n for n in sys.modules if n.split(".")[0] in ("airflow", "kubernetes", "pendulum")]:
        monkeypatch.delitem(sys.modules, name)
    for node in ast.walk(_tree()):
        for mod in ([node.module] if isinstance(node, ast.ImportFrom) else
                    [a.name for a in node.names] if isinstance(node, ast.Import) else []):
            parts = mod.split(".")
            if parts[0] in ("airflow", "kubernetes", "pendulum"):
                for i in range(1, len(parts) + 1):
                    monkeypatch.setitem(sys.modules, ".".join(parts[:i]), MagicMock())
    slack = "airflow.providers.slack.notifications.slack_webhook"
    if broken == "import":
        monkeypatch.setitem(sys.modules, slack, None)
    if broken == "create":
        sys.modules[slack].SlackWebhookNotifier.side_effect = TypeError("받는 값이 바뀜")
    dag = sys.modules["airflow.sdk"].DAG
    module = types.ModuleType("text_tags_under_test")
    exec(compile(DAG_FILE.read_text(encoding="utf-8"), str(DAG_FILE), "exec"), module.__dict__)
    callbacks = dag.call_args.kwargs["default_args"]["on_failure_callback"]
    assert len(callbacks) == (0 if broken else 1)
