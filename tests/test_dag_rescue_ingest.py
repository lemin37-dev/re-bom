"""dags/rescue_ingest.py 확인. Airflow 가 없으면 import 테스트는 건너뛴다 (로컬·CI 기본 환경에는 없음)."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

DAG_FILE = Path(__file__).resolve().parents[1] / "dags" / "rescue_ingest.py"


def _tree() -> ast.Module:
    return ast.parse(DAG_FILE.read_text(encoding="utf-8"))


def _dag_kwargs() -> dict[str, ast.expr]:
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("DAG(...) 를 찾지 못했습니다")


def test_dag_schedule_and_guards():
    kw = _dag_kwargs()
    assert ast.literal_eval(kw["dag_id"]) == "rescue_ingest"
    assert ast.literal_eval(kw["schedule"]) == "0 3 * * *"
    assert ast.literal_eval(kw["catchup"]) is False
    assert ast.literal_eval(kw["max_active_runs"]) == 1


def _pod_tasks() -> dict[str, dict[str, ast.expr]]:
    tasks = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "pod_task":
            kw = {k.arg: k.value for k in node.keywords}
            tasks[ast.literal_eval(kw["task_id"])] = kw
    return tasks


def _constants() -> dict[str, str]:
    out = {}

    def resolve(node):
        if isinstance(node, ast.Constant):
            return node.value

        if isinstance(node, ast.Name):
            return out[node.id]

        if isinstance(node, ast.Compare):
            if len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
                return resolve(node.left) == resolve(node.comparators[0])

        if isinstance(node, ast.IfExp):
            branch = node.body if resolve(node.test) else node.orelse
            return resolve(branch)

        raise ValueError("UNSUPPORTED_CONSTANT_EXPRESSION")

    for node in _tree().body:
        if not isinstance(node, ast.Assign):
            continue

        try:
            value = resolve(node.value)
        except (ValueError, KeyError):
            continue

        if isinstance(value, str):
            out.update({
                target.id: value
                for target in node.targets
                if isinstance(target, ast.Name)
            })

    return out


def _arguments(kw: dict[str, ast.expr]) -> list[str]:
    """arguments 리스트를 값으로 바꾼다. 상수 이름은 그 값으로 바꾼다."""
    consts = _constants()
    return [consts[e.id] if isinstance(e, ast.Name) else ast.literal_eval(e) for e in kw["arguments"].elts]


def test_photo_task_runs_photos_module_with_limit():
    """사진 task 는 사진 모듈을 상한(--limit)과 함께 부른다. 상한이 없으면 밀린 날 한 번에 오래 돈다."""
    kw = _pod_tasks()["rescue_photos"]
    assert ast.literal_eval(kw["cmds"]) == ["python", "-m", "rebom.ingestion.rescue_photos"]
    args = _arguments(kw)
    assert "--limit" in args
    assert int(args[args.index("--limit") + 1]) > 0


def test_incremental_pushes_run_id_to_xcom():
    """수집 task 는 XCom 을 켠다. 수집 모듈이 /airflow/xcom/return.json 에 run_id 를 쓴다."""
    kw = _pod_tasks()["rescue_incremental"]
    assert ast.literal_eval(kw["do_xcom_push"]) is True


def test_events_and_photos_receive_run_id_from_xcom():
    """이벤트·사진은 상태 파일의 last_run_id 가 아니라 이 DAG 실행의 수집 run_id(XCom)를 받는다."""
    template = _constants()["BRONZE_RUN_ID"]
    assert "xcom_pull(task_ids='rescue_incremental')" in template and "['run_id']" in template
    for task_id in ("generate_ingest_events", "rescue_photos"):
        args = _arguments(_pod_tasks()[task_id])
        assert args[args.index("--run-id") + 1] == template, task_id


def test_photo_task_runs_after_incremental():
    """사진은 Bronze 수집(last_run_id 갱신) 뒤에 돌아야 한다. 이벤트와는 나란히."""
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "rescue_incremental >> [generate_ingest_events, rescue_photos]" in src


def test_dag_only_calls_no_rebom_logic():
    """DAG 는 호출만 둔다 (AGENTS.md 3번): rebom 패키지를 import 하지 않는다."""
    for node in ast.walk(_tree()):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("rebom")
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("rebom") for a in node.names)


def test_dag_has_no_secret_values():
    """API 키는 Secret 에서만 받는다. DAG 에 키 이름을 값으로 넣지 않는다."""
    text = DAG_FILE.read_text(encoding="utf-8")
    assert "serviceKey" not in text
    env_keys = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.keyword) and node.arg == "env_vars" and isinstance(node.value, ast.Dict):
            env_keys |= {ast.literal_eval(k) for k in node.value.keys}
    assert "DATA_GO_KR_SERVICE_KEY" not in env_keys


def test_dag_imports_with_airflow():
    pytest.importorskip("airflow")
    pytest.importorskip("airflow.providers.cncf.kubernetes")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAG_FILE.parent), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    dag = bag.get_dag("rescue_ingest")
    assert dag is not None
    assert dag.max_active_runs == 1
    assert dag.catchup is False


def _silver_task_kwargs(task_id="silver_notice_apply"):
    for node in ast.walk(_tree()):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "id", None) != "KubernetesPodOperator":
            continue
        kw = {k.arg: k.value for k in node.keywords}
        if "task_id" in kw and isinstance(kw["task_id"], ast.Constant):
            if ast.literal_eval(kw["task_id"]) == task_id:
                return kw
    raise AssertionError(f"Task not found: {task_id}")


def test_silver_receives_bronze_run_id():
    args = _arguments(_silver_task_kwargs())
    assert args[args.index("--run-id") + 1] == _constants()["BRONZE_RUN_ID"]


def test_silver_uses_storage_image_and_apply():
    kw = _silver_task_kwargs()
    args = _arguments(kw)
    assert ast.literal_eval(kw["image"]).endswith("/rebom/storage:develop")
    assert ast.literal_eval(kw["namespace"]) == "rebom-storage"
    assert ast.literal_eval(kw["service_account_name"]) == "rebom-storage"
    assert ast.literal_eval(kw["cmds"]) == [
        "python", "-m", "rebom.storage.silver.run_silver_once"
    ]
    assert args[args.index("--environment") + 1] == "prod"  # 12/1 prod 전환
    assert "--apply" in args
    assert "--apply-image" not in args
    assert "--check-image" not in args
    assert "--check-photo-manifests" not in args


def test_silver_photo_uses_independent_runner():
    kw = _silver_task_kwargs("silver_photo_apply")
    args = _arguments(kw)
    assert ast.literal_eval(kw["cmds"]) == [
        "python", "scripts/storage/rebom_auto_process_photo_manifests.py"
    ]
    assert args[args.index("--bronze-run-id") + 1] == _constants()["BRONZE_RUN_ID"]
    assert "--apply" in args


def test_silver_runs_with_independent_dependencies():
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "rescue_photos >> photos_done" in src
    assert "generate_ingest_events >> silver_notice_apply" in src
    assert "photos_done >> silver_photo_apply_enabled >> silver_photo_apply" in src
    assert "[silver_notice_apply, silver_photo_apply] >> silver_gold_publish" in src

    rules = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call):
            kw = {k.arg: k.value for k in node.keywords}
            if "task_id" in kw and isinstance(kw["task_id"], ast.Constant):
                rules[kw["task_id"].value] = (
                    ast.literal_eval(kw["trigger_rule"])
                    if "trigger_rule" in kw else None
                )

    assert rules["photos_done"] == "all_done"
    assert rules["silver_notice_apply"] in (None, "all_success")
    assert rules["silver_photo_apply"] in (None, "all_success")
    assert rules["silver_gold_publish"] in (None, "all_success")
    assert "rescue_incremental >> [generate_ingest_events, rescue_photos]" in src


def test_silver_shelter_uses_storage_runner():
    kw = _silver_task_kwargs("silver_shelter_apply")
    args = _arguments(kw)

    assert ast.literal_eval(kw["image"]).endswith("/rebom/storage:develop")
    assert ast.literal_eval(kw["namespace"]) == "rebom-storage"
    assert ast.literal_eval(kw["service_account_name"]) == "rebom-storage"
    assert ast.literal_eval(kw["cmds"]) == [
        "python", "scripts/storage/rebom_run_silver_shelter.py"
    ]
    assert args[args.index("--run-id") + 1] == _constants()["BRONZE_RUN_ID"]
    assert "--apply" in args
    assert "--profile" not in args
    assert "trigger_rule" not in kw


def test_silver_shelter_runs_independently():
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "rescue_incremental >> silver_shelter_apply" in src
    assert "silver_shelter_apply >> silver_notice_apply" not in src
    assert "silver_shelter_apply >> silver_photo_apply" not in src
    assert "silver_shelter_apply >> silver_gold_publish" not in src
    assert "[silver_notice_apply, silver_photo_apply] >> silver_gold_publish" in src


def _embed_tasks() -> dict[str, dict[str, ast.expr]]:
    tasks = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "embed_task":
            kw = {k.arg: k.value for k in node.keywords}
            tasks[ast.literal_eval(kw["task_id"])] = kw
    return tasks


def test_photo_embedding_runs_after_ready_publication():
    """사진 임베딩은 Silver READY 발행 뒤에 돈다(12-01, PR #91 후속). Bronze 사진 task(photos_done) 뒤에 바로 돌지 않는다."""
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "silver_gold_publish >> check_embedding_drift >> embed_photos\n" in src
    assert "photos_done >> check_embedding_drift" not in src
    assert "load_photo_embeddings =" not in src  # RDS 반영은 sync_* 가 한다 (11/25)
    for task in ("check_embedding_drift", "embed_photos"):
        for silver_task in ("silver_notice_apply", "silver_photo_apply", "silver_shelter_apply", "silver_gold_publish"):
            assert f"{task} >> {silver_task}" not in src  # 임베딩이 Silver 를 막지 않는다
    assert _constants()["EMBED_IMAGE"].endswith("/rebom/embed:develop")


def test_photo_embedding_has_caps():
    """embed 는 상한(--limit)을 둔다. 0 이면 상한이 없어 막아야 한다."""
    embed = _arguments(_embed_tasks()["embed_photos"])
    assert embed[0] == "embed" and int(embed[embed.index("--limit") + 1]) > 0 and "--dry-run" not in embed


def test_photo_embedding_uses_prod_embed_key_name():
    """임베딩 파드는 서버 운영 전용 Gemini 키 시크릿 이름만 받는다(값은 Pod 안에서 Secrets Manager 로 읽음)."""
    assert _constants()["GEMINI_SECRET_ID"] == "rebom/embed/prod/gemini_api_key"
    assert "GEMINI_API_KEY" not in DAG_FILE.read_text(encoding="utf-8")


def test_drift_check_runs_canary_before_embed():
    """임베딩 전 모델 변화 감시: canary 가 실패하면(기본 all_success) embed 는 돌지 않는다."""
    tasks = _embed_tasks()
    assert _arguments(tasks["check_embedding_drift"]) == ["canary", "--gold-env", _constants()["GOLD_ENV"]]
    assert "trigger_rule" not in tasks["embed_photos"] and "trigger_rule" not in tasks["check_embedding_drift"]


def test_photo_embedding_reads_same_ready_publication_as_text():
    """사진 임베딩은 글 임베딩과 같은 READY 발행본(--publish-id)을 읽는다. Bronze manifest 를 읽지 않는다."""
    tasks = _embed_tasks()
    photo, text = _arguments(tasks["embed_photos"]), _arguments(tasks["embed_text"])
    for option in ("--publish-id", "--publish-bucket", "--publish-prefix"):
        assert photo[photo.index(option) + 1] == text[text.index(option) + 1], option
    assert photo[photo.index("--publish-id") + 1] == "{{ ti.xcom_pull(task_ids='silver_gold_publish')['publish_id'] }}"
    assert "--source" not in photo  # --publish-id 와 같이 쓰지 않는다 (cli._published)
    # 지금 Gold 사진 행은 버전 이름 없이 저장돼 있어 --version 을 주면 전체를 다시 보낸다 (12-01 dry-run)
    assert "--version" not in photo
    assert photo[photo.index("--image-batch") + 1] == "1"  # 요청 기록 1행 = 사진 1장 (11-23 결정)


def test_embedding_and_sync_use_one_gold_env():
    """임베딩(사진·글·canary)이 쓰는 Gold 와 동기화·운영 기록이 읽는 Gold 는 같은 GOLD_ENV 다.
    임베딩 코드가 test 발행본으로 Gold prod 에 쓰지 않으므로 Silver 와 같은 환경이다 (12/1 둘 다 prod)."""
    consts = _constants()
    assert consts["GOLD_ENV"] == consts["SILVER_ENV"] == "prod"
    for task in ("check_embedding_drift", "embed_photos", "embed_text"):
        args = _arguments(_embed_tasks()[task])
        assert args[args.index("--gold-env") + 1] == consts["GOLD_ENV"], task
        assert "--profile" not in args, task  # 파드는 노드 역할로 접속
    src = DAG_FILE.read_text(encoding="utf-8")
    assert '"--gold-env", "prod"' not in src and '"--gold-env", "test"' not in src  # 값을 직접 쓰지 않고 상수로
    assert "RDS_SYNC_GOLD_ENV" not in src


def test_text_embedding_writes_same_run_ready_publication(monkeypatch):
    source = DAG_FILE.read_text(encoding="utf-8")
    publisher = next(
        {kw.arg: kw.value for kw in node.keywords}
        for node in ast.walk(_tree())
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "KubernetesPodOperator"
        and any(kw.arg == "task_id" and isinstance(kw.value, ast.Constant)
                and kw.value.value == "silver_gold_publish" for kw in node.keywords)
    )
    constants = _constants()

    def args(node):
        return [constants[value.id] if isinstance(value, ast.Name) else ast.literal_eval(value)
                for value in node.elts]

    publish_args = args(publisher["arguments"])
    plan_args = args(_embed_tasks()["embed_text"]["arguments"])
    assert ast.literal_eval(publisher["do_xcom_push"]) is True
    assert publish_args[publish_args.index("--publish-output") + 1] == "/airflow/xcom/return.json"
    assert "silver_gold_publish >> embed_text" in source
    assert plan_args[0] == "embed-text" and "--write" in plan_args  # 12-01: 계획만 하던 task 를 쓰기로
    assert int(plan_args[plan_args.index("--limit") + 1]) >= 1000  # 하루 새·바뀐 카드보다 넉넉한 상한
    assert "embed_text >> sync_text_vector" in source  # 이번 실행의 글 벡터까지 RDS 에 올린다
    assert plan_args[plan_args.index("--publish-id") + 1] == (
        "{{ ti.xcom_pull(task_ids='silver_gold_publish')['publish_id'] }}"
    )
    for option in ("--gold-env", "--silver-env"):
        assert plan_args[plan_args.index(option) + 1] == "prod"
    from rebom.storage.silver.environment_config import get_silver_environment

    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")

    publish_env = publish_args[publish_args.index("--environment") + 1]
    silver_config = get_silver_environment(publish_env)

    assert publish_env == "prod"
    assert plan_args[plan_args.index("--silver-env") + 1] == publish_env
    assert plan_args[plan_args.index("--publish-prefix") + 1] == (
        silver_config.publish_prefix
    )
    assert plan_args[plan_args.index("--publish-bucket") + 1] == publish_args[publish_args.index("--bucket") + 1]


def test_embedding_tasks_label_openrouter_usage():
    """OpenRouter 비용 구분: 임베딩 파드는 task 이름이 든 REBOM_USAGE_TAG 를 받는다(키 값은 아님)."""
    src = DAG_FILE.read_text(encoding="utf-8")
    assert '"REBOM_USAGE_TAG": f"rebom-embed:airflow:{task_id}"' in src


def _sync_tasks() -> dict[str, list[ast.expr]]:
    tasks = {}
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "sync_task":
            tasks[ast.literal_eval(node.args[0])] = node.args
    return tasks


def test_rds_sync_tasks_routes_and_order():
    """RDS 동기화: 경로 4개, 공고는 사진을 기다리지 않고, 사진·벡터는 발행·임베딩 뒤, 태그·글 벡터는 사진 뒤 (11/23 분리안)."""
    tasks = _sync_tasks()
    assert {t: ast.literal_eval(a[2]) for t, a in tasks.items()} == {
        "sync_notice_status": "notice_status", "sync_photo_vector": "photo_vector",
        "sync_tag": "tag", "sync_text_vector": "text_vector"}
    consts = _constants()
    refs = {t: [consts[e.id] if isinstance(e, ast.Name) else ast.literal_eval(e) for e in a[3].elts]
            for t, a in tasks.items()}
    assert refs["sync_notice_status"] == ["--run-id", consts["BRONZE_RUN_ID"]]
    for t in ("sync_photo_vector", "sync_tag", "sync_text_vector"):
        assert refs[t] == ["--publish-id", consts["PUBLISH_ID"]], t
    assert consts["PUBLISH_ID"] == "silver_" + consts["BRONZE_RUN_ID"]
    assert consts["GOLD_ENV"] == "prod"
    src = DAG_FILE.read_text(encoding="utf-8")
    assert "[rds_sync_enabled, silver_notice_apply] >> sync_notice_status" in src
    assert "[silver_gold_publish, embed_photos, sync_notice_status] >> sync_photo_vector >> [sync_tag, sync_text_vector]" in src
    assert "silver_photo_apply >> sync_notice_status" not in src


def test_rds_sync_off_by_default():
    """RDS 쓰기는 Variable rebom_rds_sync_enabled 가 true 일 때만."""
    src = DAG_FILE.read_text(encoding="utf-8")
    assert 'Variable.get("rebom_rds_sync_enabled", default="false")' in src
    assert 'ShortCircuitOperator(task_id="rds_sync_enabled"' in src
    assert '"-m", "rebom.serving.sync"' in src and "--profile" not in src.split("def sync_task")[1].split("rds_sync_enabled =")[0]


# ───────── 운영 알림 (Slack) ─────────

def _edges() -> set[tuple[str, str]]:
    """a >> [b, c] >> d 를 (앞, 뒤) 이름 쌍으로 푼다. 이름이 아닌 것(목록 만들기 식)은 넘어간다."""
    def names(node):
        items = node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]
        return [i.id for i in items if isinstance(i, ast.Name)]

    edges = set()

    def walk(node):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.RShift):
            left, right = walk(node.left), names(node.right)
            edges.update((a, b) for a in left for b in right)
            return right
        return names(node)

    for node in ast.walk(_tree()):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.BinOp):
            walk(node.value)
    return edges


def _notifier() -> dict[str, ast.expr]:
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "SlackWebhookNotifier":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("SlackWebhookNotifier(...) 가 없습니다")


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
    module = types.ModuleType("rescue_ingest_under_test")
    exec(compile(DAG_FILE.read_text(encoding="utf-8"), str(DAG_FILE), "exec"), module.__dict__)
    callbacks = dag.call_args.kwargs["default_args"]["on_failure_callback"]
    assert len(callbacks) == (0 if broken else 1)


def test_failure_callback_covers_every_task():
    """default_args 에 있어 모든 작업에 걸린다. 작업이 따로 덮어쓰면 그 작업만 알림이 빠진다."""
    d = _dag_kwargs()["default_args"]
    default_args = {ast.literal_eval(k): v for k, v in zip(d.keys, d.values)}
    assert default_args["on_failure_callback"].id == "FAILURE_CALLBACKS"
    overrides = [n.arg for n in ast.walk(_tree())
                 if isinstance(n, ast.keyword) and n.arg in ("on_failure_callback", "default_args")]
    assert overrides == ["default_args"]
    assert "on_retry_callback" not in default_args  # 재시도 중에는 알리지 않는다


def test_failure_message_names_task_and_run():
    kw = _notifier()
    assert ast.literal_eval(kw["slack_webhook_conn_id"]) == "slack_rebom_alerts"
    text = ast.literal_eval(kw["text"])
    assert "{{ ti.task_id }}" in text and "{{ run_id }}" in text
    assert ast.literal_eval(kw["timeout"]) <= 30
    # 받는 값은 scheduler 파드에서 확인한 것만 쓴다 (2026-12-01)
    assert set(kw) <= {"slack_webhook_conn_id", "text", "blocks", "unfurl_links", "unfurl_media", "proxy", "timeout",
                       "attachments", "retry_handlers"}


def test_check_is_not_behind_short_circuit():
    """스위치 뒤에 있으면 스위치가 꺼진 날 trigger_rule 과 상관없이 점검까지 건너뛴다."""
    edges = _edges()
    for switch in ("silver_photo_apply_enabled", "rds_sync_enabled"):
        behind, todo = set(), [switch]
        while todo:
            cur = todo.pop()
            for a, b in edges:
                if a == cur and b not in behind:
                    behind.add(b)
                    todo.append(b)
        assert behind, switch  # 간선을 못 읽어 빈 채로 통과하는 것을 막는다
        assert not behind & {"check_run", "generate_ingest_events", "rescue_photos"}, switch


def test_check_rule_and_arguments():
    tasks = _pod_tasks()
    kw = tasks["check_run"]
    assert ast.literal_eval(kw["trigger_rule"]) == "all_done"
    assert ast.literal_eval(kw["retries"]) == 0
    assert ast.literal_eval(kw["cmds"]) == ["python", "-m", "rebom.ingestion.slack_alert"]
    args = _arguments(kw)
    assert args[0] == "check" and "--dry-run" not in args
    assert args[args.index("--photo-limit") + 1] == _arguments(tasks["rescue_photos"])[-1]
    assert "or {}" in args[args.index("--run-id") + 1]  # XCom 이 없어도 템플릿이 깨지지 않는다
    assert {("generate_ingest_events", "check_run"), ("rescue_photos", "check_run")} <= _edges()


def test_nothing_waits_for_check():
    """점검이 다른 작업을 막지 않는다. 운영 기록 요약은 점검을 만들기 전에 연결한다."""
    assert not [e for e in _edges() if e[0] == "check_run"]
    src = DAG_FILE.read_text(encoding="utf-8")
    assert src.index(">> write_ops_summary") < src.index("check_run = pod_task(")


def test_webhook_is_not_in_dag():
    assert "hooks.slack.com" not in DAG_FILE.read_text(encoding="utf-8")


def test_prod_pods_open_silver_prod_and_sync_reads_silver_env():
    """Silver prod 는 REBOM_SILVER_PROD_ENABLED=1 파드에서만 열린다(environment_config). Silver·임베딩·동기화·운영 기록
    파드가 모두 이 값을 받고, 동기화는 Silver 경로를 --silver-env 로 정한다(12/1 prod 전환)."""
    consts = _constants()
    assert consts["SILVER_PROD_ENABLED"] == "1"
    opened, closed = [], []
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "KubernetesPodOperator":
            kw = {k.arg: k.value for k in node.keywords}
            task = kw["task_id"]
            name = ast.literal_eval(task) if isinstance(task, ast.Constant) else task.id
            env = kw.get("env_vars")
            keys = [ast.literal_eval(k) for k in env.keys] if isinstance(env, ast.Dict) else []
            if "REBOM_SILVER_PROD_ENABLED" in keys:
                v = env.values[keys.index("REBOM_SILVER_PROD_ENABLED")]
                assert consts[v.id] == "1", name
                opened.append(name)
            else:
                closed.append(name)
    # task_id 2개 = embed_task(canary·embed·embed_text) 와 sync_task(동기화 4경로) 안의 파드
    assert sorted(opened) == sorted(["silver_shelter_apply", "silver_notice_apply", "silver_photo_apply",
                                     "silver_gold_publish", "write_ops_summary", "task_id", "task_id"])
    assert closed == ["task_id"]  # 수집 이미지(pod_task): Silver 를 읽지 않는다
    src = DAG_FILE.read_text(encoding="utf-8")
    assert 'arguments=[route, *ref, "--silver-env", SILVER_ENV, "--gold-env", GOLD_ENV]' in src
