"""옛 운영 기록 빈 값 채우기 (ops_backfill) — S3·RDS 없이 순수 함수만."""
from rebom.common import ops_backfill as ob

RUN = "20261209T030011-9c41a2"


def test_bronze_counts_and_silver_patch_match_prepare_notice_delta():
    raw = {"updated": [{"desertionNo": "1"}, {"desertionNo": "2"}],
           "list_notice": [{"desertionNo": "2"}, {"desertionNo": "3"}],
           "list_protect": [{"desertionNo": "3"}, {"desertionNo": " 4 "}]}
    counts = ob.bronze_counts(raw)
    assert counts == {"total_input": 6, "unique_count": 4}
    assert ob.silver_patch({"insert_count": 1, "update_count": 2}, counts)["unchanged_count"] == 1


def test_plan_fills_only_missing_values_and_lists_gold_runs():
    rows = [
        {"bronze_run_id": RUN, "stage": "silver_notice", "status": "ok", "stats": {"insert_count": 1, "update_count": 0}},
        {"bronze_run_id": RUN, "stage": "rds_notice_status", "status": "ok", "stats": {"silver_rows": 5}},
        {"bronze_run_id": RUN, "stage": "gold_photo_trait", "status": "ok", "stats": {"calls": 3}},
        {"bronze_run_id": RUN, "stage": "gold_photo_breed", "status": "ok", "stats": {"calls": 3}},
        {"bronze_run_id": RUN, "stage": "gold_image_embedding", "status": "ok", "stats": {}},  # 태깅 아님
        {"bronze_run_id": "20261210T030011-aaaaaa", "stage": "silver_notice", "status": "ok",
         "stats": {"unique_count": 9}},  # 이미 있음
        {"bronze_run_id": "20261210T030011-aaaaaa", "stage": "rds_notice_status", "status": "ok",
         "stats": {"active_total": 7}},
        {"bronze_run_id": "20261211T030011-bbbbbb", "stage": "silver_notice", "status": "ok", "stats": {}},
    ]
    bronze = {RUN: {"updated": [{"desertionNo": "1"}, {"desertionNo": "2"}]}}
    updates, skipped, gold = ob.plan(rows, bronze=bronze.get, active=lambda r: 42)
    by = {(u["run"], u["stage"]): u for u in updates}
    assert set(by) == {(RUN, "silver_notice"), (RUN, "rds_notice_status")}
    s = by[(RUN, "silver_notice")]
    assert (s["patch"]["unique_count"], s["patch"]["unchanged_count"], s["input_count"]) == (2, 1, 2)
    assert s["patch"]["backfilled"]["source"] == "bronze_raw"
    assert by[(RUN, "rds_notice_status")]["patch"]["active_total"] == 42
    assert skipped == ["20261211T030011-bbbbbb silver_notice: Bronze 원본 없음"]
    assert gold == [RUN]


def test_plan_skips_day_when_snapshot_is_gone():
    rows = [{"bronze_run_id": RUN, "stage": "rds_notice_status", "status": "ok", "stats": {}}]

    def gone(run):
        raise RuntimeError("스냅샷이 없습니다")

    updates, skipped, _ = ob.plan(rows, bronze=lambda r: None, active=gone)
    assert updates == [] and "스냅샷이 없습니다" in skipped[0]


def test_plan_reruns_gold_for_days_without_text_card():
    rows = [{"bronze_run_id": RUN, "stage": "gold_image_embedding", "status": "ok", "stats": {}},
            {"bronze_run_id": "20261210T030011-aaaaaa", "stage": "gold_text_card", "status": "ok",
             "stats": {"models": {"a → a": 1}}},
            {"bronze_run_id": "20261211T030011-bbbbbb", "stage": "bronze", "status": "ok", "stats": {}}]
    assert ob.plan(rows, bronze=lambda r: None, active=lambda r: 0)[2] == [RUN]


def test_count_protecting():
    assert ob.count_protecting([{"status_group": "PROTECTING"}, {"status_group": "CLOSED"}, {}]) == 1


def test_gold_args_use_silver_publish_prefix():
    import argparse

    a = argparse.Namespace(env="prod", gold_env=None, bucket="b", profile="rebom")
    argv = ob.gold_args(a, RUN, "silver/rescue/publish")
    assert argv[argv.index("--publish-prefix") + 1] == "silver/rescue/publish"
    assert argv[argv.index("--gold-env") + 1] == "prod" and argv[-2:] == ["--profile", "rebom"]
