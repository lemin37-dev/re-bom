"""하루 요약 문구 (rebom.common.daily_summary.build). 값은 12/2 실행을 줄여 만든 것."""
from datetime import datetime

from rebom.common import daily_summary as ds

NOW = datetime(2026, 12, 3, 4, 0, tzinfo=ds.KST)


def facts(**over):
    base = {
        "run_id": "20261203T030017-df50f6",
        "ops": {
            "stages": [
                {"stage": "bronze", "started_at": "a", "stats": {"files": {"updated": 975, "list_notice": 1659, "list_protect": 16958}}},
                {"stage": "photo", "started_at": "a", "stats": {"counts": {"to_process": 89, "stored": 86, "failed": 3, "bronze_notices": 18617}}},
                {"stage": "silver_notice", "started_at": "a", "stats": {"insert_count": 22, "update_count": 30}},
                {"stage": "gold_text_embedding", "started_at": "2026-12-01T18:19", "output_count": 1892, "stats": {"cost_usd": 0.03}},
                {"stage": "gold_text_embedding", "started_at": "2026-12-02T04:22", "output_count": 338, "stats": {"cost_usd": 0.006}},
                {"stage": "gold_image_embedding", "started_at": "a", "input_count": 68, "output_count": 68, "stats": {"cost_usd": 0.002}},
            ],
            "failures": [
                {"stage": "bronze", "reason_code": "count_mismatch",
                 "evidence": {"start_date": "2025-08-07", "total_count": 12, "received_count": 11, "known_exception": False}},
            ],
        },
        "events": {"reprocess_ids": ["x"]},
        "text_tags": {"targets": 1752, "unique_texts": 1208},
        "photo_tags": {"targets": 1341},
        "canary": {"ok": True, "min_cosine": 1.0},
        "coverage": {"protecting": 18618, "missing_vector": 0},
    }
    base.update(over)
    return base


def test_normal_day_has_both_sections_and_flow_checks():
    text = ds.build(facts(), now=NOW)
    assert text.startswith("✅ *하루 요약* 12/03 04:00 KST")
    assert "✅ *수집*  받은 19,592건 · 보호중 18,617 + 보류 1 = Silver 18,618" in text
    assert "✅ *Silver 공고*  변경 목록 975 → 같은 내용 923 건너뜀 · 바뀜 52 처리(신규 22·변경 30)" in text
    assert "📋 *매일 보는 것*" in text and "🔎 *오늘 확인할 것" in text


def test_embedding_counts_sum_all_runs():
    """같은 수집 실행에서 임베딩이 여러 번 돌면 합계 (12/3: 다시 돈 실행이 0 이라 사진 벡터가 0 으로 보임)."""
    f = facts()
    f["ops"]["stages"].append({"stage": "gold_image_embedding", "started_at": "b", "input_count": 0, "output_count": 0})
    text = ds.build(f, now=NOW)
    assert "오늘 바뀐 카드 2,230 (2번 실행 합계)" in text
    assert "✅ *사진 벡터*  68 → 68 (2번 실행 합계)" in text


def test_text_cards_count_only_summary_version():
    """글 카드 수는 운영 버전만. 실행이 더 많은 버전(@3 2번)을 고르고, 끼어든 시험 실행(@4 1번)은 수에서 빼고 비용에는 넣는다 (12/3)."""
    f = facts()
    for st in f["ops"]["stages"]:
        if st["stage"] == "gold_text_embedding":
            st["stats"]["version"] = "text_embedding@3"
    f["ops"]["stages"].append({"stage": "gold_text_embedding", "started_at": "c", "output_count": 6200,
                               "stats": {"version": "text_embedding@4", "cost_usd": 0.05}})
    text = ds.build(f, now=NOW)
    assert "오늘 바뀐 카드 2,230 (2번 실행 합계)" in text
    assert "$0.088" in text


def test_old_tag_file_is_not_shown_as_today():
    """targets.json 이 오늘 것이 아니면 어제 숫자 대신 '오늘 실행 없음' (12/3)."""
    text = ds.build(facts(photo_tags={"targets": 1341, "_written_kst": "20261202"},
                          text_tags={"targets": 5, "unique_texts": 5, "_written_kst": "20261203"}), now=NOW)
    assert "⚠️ *사진 태깅*  오늘 실행 없음 (마지막 12/02)" in text
    assert "• 사진 태깅: 오늘 실행 없음 (마지막 12/02) → Airflow photo_tags" in text
    assert "1,341" not in text and "✅ *글 태깅*  대상 5공고" in text


def test_old_canary_goes_to_check():
    text = ds.build(facts(canary={"ok": True, "min_cosine": 1.0, "_written_kst": "20261201"}), now=NOW)
    assert "오늘 기준 사진 점검 기록 없음 (마지막 12/01)" in text


def test_pending_cards_goes_to_check():
    """embed_text 계획(쓰기 없음)에 다시 만들 카드가 남으면 오늘 확인할 것 (12/3: 185개)."""
    ok = ds.build(facts(pending_cards={"planned": 0, "cards": 18504}), now=NOW)
    assert "✅ *글 카드·벡터*" in ok and "반영 대기 0" in ok
    text = ds.build(facts(pending_cards={"planned": 185, "cards": 18504}), now=NOW)
    assert "⚠️ *글 카드·벡터*" in text and "반영 대기 185" in text
    assert "• 글 카드: 태그가 바뀌었는데 벡터에 안 들어간 카드 185 (태깅보다 먼저 임베딩됐을 수 있음) → Airflow after_tagging 손 실행" in text


def test_missing_stage_is_flagged_not_dropped():
    """단계가 아예 안 돌면 줄이 사라지지 않고 ⚠️ (12/3)."""
    f = facts()
    f["ops"]["stages"] = [s for s in f["ops"]["stages"] if s["stage"] not in ("gold_image_embedding", "gold_text_embedding")]
    text = ds.build(f, now=NOW)
    assert "⚠️ *사진 벡터*  실행 기록 없음" in text
    assert "⚠️ *글 카드·벡터*  보호중 18,618 · 벡터 없음 0 · 임베딩 실행 기록 없음" in text
    assert "• 글 카드·벡터: 이번 수집 실행 기록 없음 → Airflow after_tagging › embed_text" in text


def test_photo_tag_cap_is_estimated_remaining():
    text = ds.build(facts(), now=NOW)
    assert "⚠️ *사진 태깅*  대상 1,341 → 처리 1,000 · 상한으로 남음 341(추정)" in text
    assert "사진 태깅: 상한 1,000장 도달, 약 341장 남음(추정) → Airflow photo_tags › tag_photos" in text


def test_text_tag_cap_uses_requests_not_notices():
    """글 태깅 상한은 서로 다른 글(요청) 수 기준. 공고 1,752건이어도 요청 1,208번이면 상한 안."""
    assert "✅ *글 태깅*  대상 1,752공고 · 요청 1,208번" in ds.build(facts(), now=NOW)
    over = ds.build(facts(text_tags={"targets": 3000, "unique_texts": 2500}), now=NOW)
    assert "글 태깅: 상한 2,000번 도달, 약 500번 남음(추정)" in over


def test_count_gap_one_is_check_two_goes_top_and_ignores_ops_known_flag():
    one = ds.build(facts(), now=NOW)
    assert "2025-08-07: 12건 중 11건 받음 (1건 차이, null 레코드 추정)" in one
    assert "🚨 *확인 필요*" not in one
    f = facts()
    f["ops"]["failures"] = [{"stage": "bronze", "reason_code": "count_mismatch",
                             "evidence": {"start_date": "2026-11-30", "total_count": 10, "received_count": 7,
                                          "known_exception": True}}]
    two = ds.build(f, now=NOW)
    assert two.startswith("⚠️") and "🚨 *확인 필요*" in two and "10건 중 7건 받음 (3건 차이)" in two


def test_missing_vector_and_canary_go_to_check():
    text = ds.build(facts(coverage={"protecting": 18618, "missing_vector": 2},
                          canary={"ok": False, "min_cosine": 0.97}), now=NOW)
    assert "보호중인데 벡터 없는 공고 2" in text
    assert "기준 사진 코사인 0.97" in text


def test_read_errors_are_listed_not_raised():
    f = facts(read_errors=["coverage: AccessDenied"])
    f.pop("coverage")
    text = ds.build(f, now=NOW)
    assert "요약: coverage: AccessDenied 기록 못 읽음 (요약 쪽 접속 문제, 작업 실패 아님)" in text


def test_missing_bronze_goes_top():
    text = ds.build({"run_id": None}, now=NOW)
    assert text.startswith("⚠️") and "수집 기록을 읽지 못함" in text


def test_manual_run_is_marked():
    assert "(손 실행)" in ds.build(facts(), now=NOW, manual=True)


def test_no_check_items_says_none():
    f = facts(photo_tags={"targets": 10}, events={}, coverage={"protecting": 18617, "missing_vector": 0})
    f["ops"]["failures"] = []
    f["ops"]["stages"][1]["stats"]["counts"].update(failed=0, stored=89)
    text = ds.build(f, now=NOW)
    assert "🔎 *오늘 확인할 것* 없음" in text


def test_main_dry_run_never_raises(monkeypatch, capsys):
    """모으다 터져도 종료 코드 0, 실패 문구를 낸다."""
    from rebom.ingestion import slack_alert

    monkeypatch.setattr(slack_alert, "_client", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert ds.main(["--dry-run"]) == 0
    assert "만들기 실패 (RuntimeError)" in capsys.readouterr().out


def test_cost_is_daily_sum_including_manual_runs():
    """비용은 마지막 실행이 아니라 하루 합계 (12/2 결정). 0.03 + 0.006 + 0.002."""
    assert "💰 *비용(임베딩)*  $0.038" in ds.build(facts(), now=NOW)


def test_no_run_today_goes_top():
    """9시에 오늘 수집 실행이 없으면 맨 위 확인 필요 (마지막 수집이 어제)."""
    text = ds.build(facts(), now=datetime(2026, 12, 4, 9, 0, tzinfo=ds.KST))
    assert text.startswith("⚠️") and "오늘 수집 실행 없음 (마지막 수집 12/03)" in text


def test_monday_adds_weekend_items_with_day_tag():
    """월요일엔 토·일 실행의 확인 필요만 [토]·[일] 을 붙여 앞에 (12/3: 서버가 주말 낮에 꺼짐, 12/4: 확인할 것은 빼기)."""
    sat = datetime(2026, 12, 5, 9, 0, tzinfo=ds.KST)
    sun = datetime(2026, 12, 6, 9, 0, tzinfo=ds.KST)
    mon = datetime(2026, 12, 7, 9, 20, tzinfo=ds.KST)
    sat_facts = facts(run_id="20261205T030010-aaaaaa")
    weekend = ds.weekend_parts([(sat, sat_facts), (sun, None)])
    text = ds.build(facts(run_id="20261207T030010-bbbbbb"), now=mon, weekend=weekend)
    assert "🚨 *확인 필요*" in text and "• [일] 수집 실행 없음 → Airflow rescue_ingest" in text
    assert "[토] 수집 2025-08-07" not in text  # 주말 확인할 것은 가져오지 않음 (12/4 안 ②)
    assert "[토] 오늘 수집 실행 없음" not in text  # 토요일 실행은 토요일 기준으로 판단


def test_monday_quiet_weekend_says_none():
    f = facts(photo_tags={"targets": 10}, events={}, coverage={"protecting": 18617, "missing_vector": 0})
    f["ops"]["failures"] = []
    f["ops"]["stages"][1]["stats"]["counts"].update(failed=0, stored=89)
    text = ds.build(f, now=NOW, weekend=([], []))
    assert "• 주말(토·일) 확인 필요 없음" in text


def test_airflow_failed_goes_top_and_retried_to_check():
    """실패 task 는 맨 위 확인 필요, 재시도 후 성공은 오늘 확인할 것 (12/3: 03:24 재시도 3개)."""
    t = lambda dag, task: {"dag": dag, "task": task, "run": "r1", "start": "2026-12-02T18:24:59Z", "state": "x", "try": 2}
    text = ds.build(facts(airflow={"total": 40, "failed": [t("photo_tags", "tag_photos")],
                                   "retried": [t("rescue_ingest", "embed_photos"), t("text_tags", "tag_texts")]}), now=NOW)
    assert text.startswith("⚠️") and "⚠️ *Airflow 실행*  task 40 · 실패 1 · 재시도 후 성공 2" in text
    assert "• 실패: photo_tags › tag_photos (12/03 03:24) → Airflow photo_tags › 실행 r1 로그" in text
    assert "• 재시도 후 성공 2: rescue_ingest › embed_photos (12/03 03:24), text_tags › tag_texts (12/03 03:24)" in text


def test_airflow_quiet_and_read_error():
    ok = ds.build(facts(airflow={"total": 30, "failed": [], "retried": []}), now=NOW)
    assert "✅ *Airflow 실행*  task 30 · 실패 0 · 재시도 후 성공 0" in ok
    err = ds.build(facts(read_errors=["airflow: ConnectionError"]), now=NOW)
    assert "요약: airflow: ConnectionError 기록 못 읽음 (요약 쪽 접속 문제, 작업 실패 아님)" in err and "Airflow 실행" not in err


def test_airflow_window_monday_from_friday():
    assert ds.airflow_since(datetime(2026, 12, 7, 9, 20, tzinfo=ds.KST)).day == 4
    assert ds.airflow_since(datetime(2026, 12, 8, 9, 20, tzinfo=ds.KST)).day == 7


def test_photo_failures_show_reasons():
    from rebom.common.daily_summary import _photo_reasons
    fails = [{"stage": "photo", "bronze_run_id": "r", "reason_code": c}
             for c in ["not_found"] * 2 + ["replaced_not_found", "gave_up"]]
    fails.append({"stage": "photo", "bronze_run_id": "old", "reason_code": "not_found"})
    assert _photo_reasons({"ops": {"failures": fails}}, "r") == " (404 3 · 포기 1)"
    assert _photo_reasons({"ops": {"failures": []}}, "r") == ""


def test_blocks_table_and_color_bars():
    """Block Kit: 확인 필요 = 빨강, 매일 보는 것 = 표, 확인할 것 = 노랑 (12/3 시험 전송으로 웹훅 동작 확인)."""
    t = {"dag": "photo_tags", "task": "tag_photos", "run": "r1", "start": "2026-12-02T18:24:59Z", "state": "failed", "try": 1}
    b = ds.blocks(facts(airflow={"total": 40, "failed": [t], "retried": []}), now=NOW)
    assert b["blocks"][0]["text"]["text"].startswith("⚠️ 하루 요약 12/03 04:00 KST")
    red, daily, check = b["attachments"]
    assert red["color"] == ds.RED and "photo_tags › tag_photos" in red["blocks"][0]["text"]["text"]
    rows = daily["blocks"][1]["rows"]
    assert daily["blocks"][1]["type"] == "table" and [c["text"] for c in rows[0]][1:] == ["단계", "결과"]
    assert any(r[1]["text"] == "Airflow 실행" and r[0]["text"] == "⚠️" for r in rows)
    assert daily["color"] == ds.YELLOW  # ⚠️ 줄이 있음
    assert check["color"] == ds.YELLOW and check["blocks"][0]["text"]["text"].startswith("*🔎 오늘 확인할 것")


def test_blocks_quiet_day_has_no_red_bar():
    f = facts(photo_tags={"targets": 10}, events={}, coverage={"protecting": 18617, "missing_vector": 0})
    f["ops"]["failures"] = []
    f["ops"]["stages"][1]["stats"]["counts"].update(failed=0, stored=89)
    b = ds.blocks(f, now=NOW)
    assert [a["color"] for a in b["attachments"]] == [ds.GREEN, ds.GREEN]


def test_deliver_falls_back_to_text_when_blocks_rejected():
    calls = []

    def send(url, text, extra=None):
        calls.append(bool(extra))
        return not extra  # Block Kit 거절
    assert ds.deliver("u", "첫 줄\n나머지", {"blocks": []}, send) is True
    assert calls == [True, False]
    calls.clear()
    assert ds.deliver("u", "글", None, send) is True and calls == [False]


def test_check_items_split_title_and_hint_and_group_gaps():
    """확인할 것은 굵은 제목 + 회색 안내 줄, 수집 1건 차이는 날짜를 묶어 한 항목 (12/3 안 1)."""
    items = ds._check_items([
        "• 수집 2023-02-11: 2건 중 1건 받음 (1건 차이, null 레코드 추정) → Airflow rescue_ingest › rescue_incremental",
        "• 수집 2025-08-07: 12건 중 11건 받음 (1건 차이, null 레코드 추정) → Airflow rescue_ingest › rescue_incremental",
        "• Silver: 보류 공고 1건 → Airflow rescue_ingest › generate_ingest_events",
        "• 재시도 후 성공 1: a › b (12/03 03:24) → 결과는 정상. 여러 개가 같은 시각이면 스케줄러 재시작 의심",
    ])
    assert items[0] == ("*수집* 1건 차이 2일 (null 레코드 추정)", "2023-02-11 · 2025-08-07 → rescue_ingest › rescue_incremental")
    assert ("*Silver* 보류 공고 1건", "→ rescue_ingest › generate_ingest_events") in items
    assert ("*재시도 후 성공 1* a › b (12/03 03:24)", "결과는 정상. 여러 개가 같은 시각이면 스케줄러 재시작 의심") in items
    blocks = ds._check_blocks(items)
    assert [b["type"] for b in blocks] == ["section", "context"] * 3


def test_openrouter_line_and_near_limit_check():
    keys = [{"name": "tag-img", "usage": 46.0, "limit": 50.0}, {"name": "embed", "usage": 0.5, "limit": 20.0},
            {"name": "search-llm", "usage": 0.004, "limit": None}]
    text = ds.build(facts(openrouter=keys), now=NOW)
    assert "⚠️ *OpenRouter 키*  합계 $46.50 · 최고 tag-img 92% ($46.00/$50)" in text
    assert "• OpenRouter: tag-img 키 한도의 92% ($46.00/$50) → OpenRouter Keys 화면에서 한도 올리거나 사용 확인" in text
    quiet = ds.build(facts(openrouter=keys[1:]), now=NOW)
    assert "✅ *OpenRouter 키*" in quiet and "• OpenRouter:" not in quiet


def test_text_version_follows_ops_not_constant():
    """12/4: after_tagging 이 @4 로 바뀌었는데 요약이 @3 을 봐서 '임베딩 실행 기록 없음'. ops 에 남은 버전을 따른다."""
    f = facts()
    f["ops"]["stages"] = [s for s in f["ops"]["stages"] if s["stage"] != "gold_text_embedding"]
    f["ops"]["stages"].append({"stage": "gold_text_embedding", "started_at": "2026-12-03T18:29", "output_count": 189,
                               "stats": {"version": "text_embedding@5", "cost_usd": 0.01}})
    assert ds.text_version(f) == "text_embedding@5"
    text = ds.build(f, now=NOW)
    assert "오늘 바뀐 카드 189" in text and "(@5)" in text and "임베딩 실행 기록 없음" not in text
    f["ops"]["stages"] = [s for s in f["ops"]["stages"] if s["stage"] != "gold_text_embedding"]
    assert ds.text_version(f) == ds.TEXT_EMBEDDING_VERSION


def test_manual_failure_goes_to_check_not_top():
    t = {"dag": "photo_tags", "task": "select_targets", "run": "manual__2026-12-03T04:35", "start": "2026-12-03T04:35:33Z",
         "state": "failed", "try": 1}
    text = ds.build(facts(airflow={"total": 34, "failed": [], "manual_failed": [t], "retried": []}), now=NOW)
    assert "🚨" not in text.split("📋")[0]
    assert "✅ *Airflow 실행*  task 34 · 실패 0 · 재시도 후 성공 0 · 손 실행 실패 1" in text
    assert "• 손 실행 실패: photo_tags › select_targets (12/03 13:35)" in text


def test_vector_missing_by_kind_warns_only_card_species():
    """12/4: @4 는 개만 대상. 고양이·기타 벡터 없음은 수만 보이고 경고는 개만."""
    cov = {"protecting": 18512, "missing_vector": 0,
           "by_kind": {"고양이": {"total": 2838, "missing": 2838}, "개": {"total": 15456, "missing": 0},
                       "기타": {"total": 218, "missing": 218}}}
    text = ds.build(facts(coverage=cov), now=NOW)
    assert "벡터 없음 개 0/15,456 · 고양이 2,838/2,838 · 기타 218/218" in text
    assert "• 글 벡터:" not in text


def test_card_species_of_reads_species_templates(monkeypatch):
    """12/7: @6 은 고양이 C1 도 만든다 → 고양이 벡터 없음도 경고 대상. @4 는 개만."""
    from rebom.embedding import text_version
    monkeypatch.setattr(text_version, "registered", lambda catalog, env: [
        {"version": "text_embedding@4", "config": {"template_version": "A4"}},
        {"version": "text_embedding@6", "config": {"template_version": "A4",
                                                  "species_templates": {"cat": {"template_version": "C1"}}}}])
    assert ds.card_species_of(None, None, "text_embedding@4") == ("dog",)
    assert ds.card_species_of(None, None, "text_embedding@6") == ("dog", "cat")
    assert ds.card_species_of(None, None, "text_embedding@9") == ("dog",)
