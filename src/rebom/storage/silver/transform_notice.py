
from rebom.storage.cleaning.age import parse_age
from rebom.storage.cleaning.breed import parse_breed
from rebom.storage.cleaning.color import parse_color, parse_color_tags
from rebom.storage.cleaning.date import parse_date
from rebom.storage.cleaning.status import parse_status
from rebom.storage.cleaning.weight import parse_weight


# 2026-11-30 결정으로 정제행에서 뺀 칸. 읽는 곳이 없거나 다른 칸과 값이 같다.
#   rfid_yn(동물등록번호 여부), end_reason_text(= closure_reason_code 원문), weight_min_kg·weight_max_kg(weight_kg 만 둠),
#   quality_warning, notice_date(= notice_start_date), color_normalized(color_tag·color_pattern 만 둠), u60_at_notice
# 이미 있는 Iceberg 표에서 칸을 지우기 전에도(scripts/storage/rebom_drop_retired_notice_columns.py, 사람이 실행)
# 실행이 깨지지 않도록 변경 비교와 적재 검사는 이 칸을 건너뛴다. 모든 표에서 지운 뒤에는 이 목록을 비워도 된다.
RETIRED_NOTICE_FIELDS = frozenset({
    "rfid_yn", "end_reason_text", "weight_min_kg", "weight_max_kg",
    "quality_warning", "notice_date", "color_normalized", "u60_at_notice",
})


def transform_notice(raw, source_type=None):
    desertion_no = raw.get("desertionNo")

    if not desertion_no or not str(desertion_no).strip():
        raise ValueError("desertionNo is required")

    birth_year, age_note = parse_age(raw.get("age"))
    _weight_min, weight_max, weight_status = parse_weight(raw.get("weight"), raw.get("upKindNm"))
    status_group, closure_reason = parse_status(raw.get("processState"))
    _color_normalized, color_status = parse_color(raw.get("colorCd"))
    breed = parse_breed(raw)

    # 상태가 비었는데 보호중 목록에서 온 공고는 보호중으로 본다.
    # (예전 quality_warning 칸은 읽는 곳이 없어 2026-11-30 결정으로 뺐다)
    if (
        not raw.get("processState")
        and source_type == "list_protect"
    ):
        status_group = "PROTECTING"

    result = {
        "desertion_no": str(desertion_no),
        "notice_no": raw.get("noticeNo"),
        "care_reg_no": raw.get("careRegNo"),
        "special_mark": raw.get("specialMark"),
        "sfe_soci": raw.get("sfeSoci"),
        "sfe_health": raw.get("sfeHealth"),
        "health_chk": raw.get("healthChk"),
        "vaccination_chk": raw.get("vaccinationChk"),
        "info_text": " ".join(
            str(raw[key]).strip()
            for key in ("sfeSoci", "sfeHealth", "specialMark")
            if raw.get(key) is not None and str(raw[key]).strip()
        ) or None,
        "happen_place": raw.get("happenPlace"),
        "org_name": raw.get("orgNm"),
        "sex_code": raw.get("sexCd"),
        "neuter_code": raw.get("neuterYn"),
        "source_updated_at_raw": raw.get("updTm"),
        "age_raw": raw.get("age"),
        "birth_year": birth_year,
        "age_note": age_note,
        "weight_raw": raw.get("weight"),
        "weight_kg": weight_max,
        "size": (
            "small" if weight_max < 10
            else "medium" if weight_max < 25
            else "large"
        ) if (
            weight_max is not None
            and (
                str(raw.get("upKindCd") or "").strip() == "417000"
                or str(raw.get("upKindNm") or "").strip().strip("[]") == "\uac1c"
            )
        ) else None,
        "weight_parse_status": weight_status,
        "process_state_raw": raw.get("processState"),
        "status_group": status_group,
        "closure_reason_code": closure_reason,
        "happen_date": parse_date(raw.get("happenDt")),
        "notice_start_date": parse_date(raw.get("noticeSdt")),
        "notice_end_date": parse_date(raw.get("noticeEdt")),
        "color_raw": raw.get("colorCd"),
        "color_parse_status": color_status,
        "color_tag": parse_color_tags(raw.get("colorCd"), raw.get("upKindNm"))[0],
        "color_pattern": parse_color_tags(raw.get("colorCd"), raw.get("upKindNm"))[1],
    }

    result.update(breed)

    breed_name = str(raw.get("kindNm") or "")
    breed_code = str(raw.get("kindCd") or "").strip()
    result["is_mix"] = breed_code in {"000114", "000219", "000223", "000115"} or "\uBBF9\uC2A4" in breed_name

    return result
