"""글 카드 LLM 정리(A4) — 실험실과 서버가 같이 쓰는 코드 (12-02).

공고 자유 글(특징·사회성·건강)을 Haiku 5.5 로 정리한 결과를 Gold 에 기록하고, 같은 입력은 다시 부르지 않는다.
태깅과 같은 구조를 쓴다(새 Gold 표 없음):
- gold_version_registry: task text_card, version text_card@N, config = 모델·공급자·프롬프트 지문·스키마 지문·입력 규칙
- gold_inference_log: (animal, 공고번호, text_card, text_card@N, input_hash) → status ok, detail = LLM 출력 JSON
- gold_model_request_log: 요청마다 모델·토큰·비용·원문 응답

재사용 규칙: 같은 공고 · 같은 버전 · 같은 input_hash 의 ok 행이 Gold 에 있으면 LLM 을 부르지 않는다(plan).
그래서 로컬 실험실에서 만든 결과를 `import` 로 옮겨 두면 서버는 그사이 바뀐 공고만 새로 부른다.
input_hash 는 build_input 이 만든 입력(가린 글 + 성격 태그 이름)의 지문이라, 서버도 반드시 이 함수로 입력을 만든다.
Haiku 5.5 는 temperature 를 기본값 밖으로 보내면 거절하므로 보내지 않는다. 재현성의 근거는 이 저장본이다.

    python -m rebom.embedding.card_llm config                                   # 등록할 설정 JSON 과 해시
    python -m rebom.embedding.card_llm import --file data/a3_lab/a4_llm.jsonl --env prod --version text_card@1
    python -m rebom.embedding.card_llm import ... --write                         # Gold 쓰기
    python -m rebom.embedding.card_llm generate --env prod --version text_card@1 [--write]   # Gold 에 없는 공고만 부름
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rebom.embedding.text_card import LEADING_ID, PHONE

TASK = "text_card"
SUBJECT = "animal"
PROMPT_LABEL = "card-a4-llm-v1-lab"  # 실험실(12-02)에서 만든 기록과 같은 이름이어야 재사용된다. 등록 버전(text_card@N)은 config 지문으로 묶는다
INPUT_RULE = "a4-input-v1: 특징·사회성·건강·성격 태그, 빈 칸 뺌, 관리번호 지움, 전화번호 [번호]"
MODEL = "anthropic/claude-haiku-5.5"  # serving/query_rewrite.MODEL 과 같음
PROVIDER = "anthropic"

HEALTH_LEVELS = ("good", "seems", "recovered", "sick", "none")
# 자유 글이 하나도 없는 공고(입력이 빔)는 부르지 않고 빈 출력으로 카드를 만든다(털색·검진·접종·크기만)
EMPTY_OUTPUT = {"personality": [], "appearance": [], "health_level": "none", "health": [], "other": [],
                "rewritten": [], "dropped": []}
DROP_REASONS = ("filter_item", "rescue_info", "admin", "promo", "status", "no_info", "number_noise", "duplicate", "age")

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["personality", "appearance", "health_level", "health", "other", "rewritten", "dropped"],
    "properties": {
        "personality": {"type": "array", "items": {"type": "string"}},
        "appearance": {"type": "array", "items": {"type": "string"}},
        "health_level": {"type": "string", "enum": list(HEALTH_LEVELS)},
        "health": {"type": "array", "items": {"type": "string"}},
        "other": {"type": "array", "items": {"type": "string"}},
        "rewritten": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["from", "to"],
            "properties": {"from": {"type": "string"}, "to": {"type": "string"}}}},
        "dropped": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "reason"],
            "properties": {"text": {"type": "string"}, "reason": {"type": "string", "enum": list(DROP_REASONS)}}}},
    },
}

SYSTEM = """유기견 입양 공고의 자유 글(특징·사회성·건강)을 검색 카드용으로 정리한다.
카드는 사용자가 쓴 문장과 임베딩 유사도로 비교된다. 필터(품종·성별·중성화·체중·털색 계열·지역)는 따로 걸리므로 카드에 넣지 않는다.

원칙
1. 입력 글에 있는 사실만 쓴다. 새 사실을 만들거나 짐작하지 않는다. 뜻이 유지되는 선에서 표현만 짧게 다듬는다.
2. 나쁜 사실(사나움, 입질, 경계, 질병, 상처, 치료 필요)은 순하게 고치지 않고 뜻 그대로 남긴다.
3. 부정문은 원래 뜻 안에서만 긍정으로 바꾼다. 예: '경계심이 없으며' → '낯선 사람에게도 편안함'.
   뜻이 애매하면 바꾸지 말고 빼서 dropped 에 no_info 로 남긴다. 바꾼 것은 rewritten 에 {from: 원문, to: 바꾼 말}로 남긴다.
4. '귀여운'처럼 공고 원문에 있는 느낌 말은 남긴다(personality 또는 other). 원문에 없는 느낌 말은 만들지 않는다.
5. 입력의 '성격 태그'는 카드에 따로 붙는다. 같은 뜻의 말(예: 태그 '순함'과 '순한', '온순함')은 personality 에 다시 쓰지 않는다.
   태그와 다른 행동·성격 말(사람을 잘 따름, 애교 많음, 산책 매너 좋음, 얌전함, 차분함, 배변 잘 가림 등)은 personality 에 쓴다.

칸
- personality: 성격·행동 말. 짧은 명사구로 (예: 사람을 잘 따름, 애교 많음, 얌전함, 낯가림 조금, 입질 있음)
- appearance: 생김새 말. 몸 일부의 무늬·생김새 (예: 귀와 눈이 작음, 발톱이 김, 가슴에 흰 털, 다리가 짧은 편, 보통 체형).
  몸 전체 털색만 말하는 것(예: '흰색 개', '검정색 믹스')은 카드에 털색이 따로 있으므로 dropped(duplicate)
- health_level: 건강 단계 하나
  good: '건강 양호', '양호', '건강함', '건강하게 잘 먹음'처럼 건강하다고 분명히 쓴 것
  seems: '건강상 큰 문제는 없어 보입니다'처럼 보호소가 '~없어 보인다'고 쓴 것 (보호소 상투 문구 포함)
  recovered: '치료 완료', '완치', '다 나음'이라고 적힌 것만. 치료 중이거나 끝났는지 모르면 sick
  sick: 지금의 질병·상처·치료 중·치료 필요, 양성 판정 (예: 피부병 있음, 심장사상충 양성, 오른쪽 눈 치료 필요, 눈곱, 콧물)
  none: 건강 언급이 없거나 '특이사항 없음', '이상 없음', '해당없음'처럼 건강인지 알 수 없는 것
  여러 개면 sick > recovered > good > seems > none 순으로 하나만
- health: 건강 문장. recovered 면 병 이름과 '치료 완료'를 남긴다(예: 심장사상충 치료 완료). sick 이면 원문 뜻 그대로(예: 피부병 있음).
  good·seems 는 '건강 양호'·'건강해 보임' 같은 단계 말을 쓰지 않는다(코드가 붙인다). 그 밖의 건강 사실(예: 잘 먹음)만
- other: 위에 안 들어가는 입양에 의미 있는 특징 (예: 장난을 잘 침, 다른 개와 잘 지냄). 없으면 빈 목록
- dropped: 카드에서 뺀 조각과 이유
  filter_item: 품종·성별(암컷·수컷)·중성화·체중·털색 계열
  rescue_info: 구조 경위·구조 장소·주소·무리 수(예: 14마리 중 1마리, 7남매)·어미와 함께·목줄·목걸이를 하고 입소
  admin: 칩 있음·없음, 관리번호(예: 북구1-71, 4R6), 연락처, 날짜 기록
  promo: 입양 홍보 문구(많은 관심 바랍니다, 엄마아빠를 찾아요, 입양이 될 수 있도록)
  status: 진행 상태(입양처 있음, 공고 중 입양 가능)
  no_info: 특이사항 없음, 이상 없음, 해당없음, 뜻이 애매해 바꾸지 않은 부정문
  number_noise: 숫자만 있는 칸
  duplicate: 다른 칸이나 털색과 같은 말의 반복
  age: 나이·개월 수(나이는 카드에 따로 붙는다)

출력은 JSON 하나. 모든 말은 한국어, 원문 표현을 최대한 살린다.
"""


@dataclass(frozen=True)
class Prompt:
    """LLM 정리 프롬프트 한 벌. 개(A4)와 고양이(C1, embedding/cat_card.py)가 따로 갖고, 등록 버전(text_card@N)도 따로다."""

    label: str
    system: str
    input_rule: str
    schema_name: str
    schema: Mapping[str, Any] | None = None  # 출력 스키마. None 이면 SCHEMA(A4·C1). C2 는 tag_phrases 칸을 더한다(12-08)

    @property
    def output_schema(self) -> Mapping[str, Any]:
        return self.schema if self.schema is not None else SCHEMA


DOG = Prompt(PROMPT_LABEL, SYSTEM, INPUT_RULE, "card_a4")


# ---- 카드 조립 (12-02 팀 확정: 나이 없음 · 태그와 같은 뜻의 LLM 말 제거 · 끝에 '크기: …') -----------------------------

HEALTH_WORD = {"good": "건강 양호", "seems": "건강해 보임", "recovered": "건강 회복"}
SIZE_WORD = {"small": "소형견", "medium": "중형견", "large": "대형견"}
_SUFFIX = re.compile(r"\s*(함|한|하고|하며|하다|임|있음|많음|많은|이 많음|이 있음)$")


def _stem(word: str) -> str:
    return _SUFFIX.sub("", " ".join(str(word).split()))


def dedupe_personality(tags: Iterable[str], phrases: Iterable[str]) -> list[str]:
    """LLM 성격 말 중 태그와 같은 말(태그 '활발' + '활발함')과 서로 겹치는 말을 뺀다."""
    seen = {_stem(t) for t in tags}
    out = []
    for p in phrases:
        k = _stem(p)
        if k and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def record_phrase(health_chk: str | None, vaccination_chk: str | None) -> list[str]:
    """검진·접종 칸. 검진은 항목이지 결과가 아니라 병 이름을 쓰지 않는다(쓰면 exclude 감점을 받음)."""
    out = []
    vac = [v.strip() for v in re.split(r"[,/·]", vaccination_chk or "") if v.strip()]
    if vac:
        out.append(f"예방접종({'·'.join(dict.fromkeys(vac))}) 받음")
    if (health_chk or "").strip():
        out.append("건강검진 받음")
    return out


def size_phrase(size: str | None, birth_year: int | None, this_year: int) -> str | None:
    """필터와 같은 Silver size(체중 오류로 비면 None). 그해에 난 개는 '지금은'(다 클 크기를 모름).
    나이 말 자체는 카드에 넣지 않는다(출생 연도만 있어 개월 수를 모름, 12-02 팀 확정)."""
    word = SIZE_WORD.get(size or "")
    if not word:
        return None
    return f"지금은 {word}" if birth_year == this_year else word


def health_level(output: Mapping[str, Any]) -> str:
    level = output.get("health_level")
    return level if level in HEALTH_LEVELS else "none"


def card_text(row: Mapping[str, Any], personality_labels: Iterable[str], output: Mapping[str, Any],
              this_year: int) -> str:
    """Silver 공고 행 + 성격 태그 이름 + LLM 출력 → A4 카드 글.
    예: '털색 진갈색. 성격: 친화적, 활발, 사람을 좋아함. 건강: 건강 양호, 예방접종(종합백신) 받음. 크기: 소형견.'"""
    tags = list(personality_labels)
    level = health_level(output)
    health = [str(x) for x in output.get("health") or []]
    if level == "recovered":
        health = [HEALTH_WORD[level] + (f"({', '.join(health)})" if health else "")]
    elif level in HEALTH_WORD:
        health = [HEALTH_WORD[level]] + health
    parts = []
    if (row.get("color_raw") or "").strip():
        parts.append(f"털색 {row['color_raw'].strip()}")
    personality = tags + dedupe_personality(tags, output.get("personality") or [])
    sections = (("성격", personality), ("생김새", list(output.get("appearance") or [])),
                ("건강", health + record_phrase(row.get("health_chk"), row.get("vaccination_chk"))),
                ("특징", list(output.get("other") or [])))
    parts += [f"{name}: " + ", ".join(dict.fromkeys(values)) for name, values in sections if values]
    size = size_phrase(row.get("size"), row.get("birth_year"), this_year)
    if size:
        parts.append(f"크기: {size}")
    return ". ".join(parts) + "." if parts else ""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def mask(text: str | None) -> str:
    """카드 템플릿(text_card.persona)과 같은 가림: 앞의 관리번호 지움, 공백 정리, 전화번호 [번호]."""
    s = LEADING_ID.sub("", str(text or ""), count=1)
    s = " ".join(s.split())
    return PHONE.sub("[번호]", s)


def build_input(special_mark: str | None, sfe_soci: str | None, sfe_health: str | None,
                personality_labels: Iterable[str]) -> dict[str, str]:
    """LLM 입력. 서버·실험실 모두 이 함수로 만든다(input_hash 가 같아야 재사용된다). 빈 칸은 뺀다."""
    raw = {"특징": mask(special_mark), "사회성": mask(sfe_soci), "건강": mask(sfe_health),
           "성격 태그": "·".join(personality_labels)}
    return {k: v for k, v in raw.items() if v}


def input_hash(payload: Mapping[str, str]) -> str:
    return _sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def config(prompt: Prompt = DOG) -> dict[str, Any]:
    """gold_version_registry 에 text_card@N 으로 등록할 설정. 프롬프트·스키마·입력 규칙이 바뀌면 지문이 바뀐다 → 새 버전."""
    return {"model_id": MODEL, "provider": PROVIDER, "prompt_label": prompt.label, "prompt_sha256": _sha(prompt.system),
            "schema_sha256": _sha(json.dumps(prompt.output_schema, ensure_ascii=False, sort_keys=True)),
            "input_rule": prompt.input_rule}


def plan(inputs: Mapping[str, Mapping[str, str]], done: set[tuple[str, str]]) -> list[str]:
    """LLM 을 불러야 하는 공고. done = Gold 의 (공고번호, input_hash) ok 행."""
    return [no for no, payload in inputs.items() if payload and (no, input_hash(payload)) not in done]


def check_record(rec: Mapping[str, Any], prompt: Prompt = DOG) -> str | None:
    """옮기기 전 확인. 문제가 있으면 이유."""
    if rec.get("prompt_version") != prompt.label:
        return "prompt_label_mismatch"
    payload = rec.get("input") or {}
    if input_hash(payload) != rec.get("input_sha256"):
        return "input_hash_mismatch"
    if any(PHONE.search(v) for v in payload.values()):
        return "unmasked_phone"
    out = rec.get("output") or {}
    if out.get("health_level") not in HEALTH_LEVELS or not isinstance(out.get("dropped"), list):
        return "bad_output"
    return None


def inference_row(rec: Mapping[str, Any], version: str, run_id: str, ts: datetime) -> dict[str, Any]:
    return {"subject_type": SUBJECT, "subject_key": rec["no"], "task": TASK, "version": version,
            "input_hash": rec["input_sha256"], "status": "ok", "attempts": 1, "tag_count": None, "last_error": None,
            "gold_run_id": run_id, "gold_updated_at": ts,
            "detail": json.dumps({"output": rec["output"], "prompt_label": rec["prompt_version"],
                                  "model": rec.get("model")}, ensure_ascii=False)}


def request_row(rec: Mapping[str, Any], version: str, run_id: str, ts: datetime) -> dict[str, Any]:
    at = datetime.fromisoformat(rec["requested_at"]) if rec.get("requested_at") else ts
    tokens = rec.get("tokens") or [None, None]
    return {"request_id": rec.get("request_id"), "subject_type": SUBJECT, "subject_key": rec["no"], "task": TASK,
            "prompt_version": rec["prompt_version"], "run_no": 1, "requested_model": MODEL,
            "response_model": rec.get("model"), "provider": PROVIDER, "canonical_slug": None, "media_resolution": None,
            "prompt_tokens": tokens[0], "completion_tokens": tokens[1], "reasoning_tokens": None,
            "cost_usd": rec.get("cost"), "latency_ms": rec.get("ms"), "attempts": 1, "status": "ok", "error_code": None,
            "raw_answer": json.dumps(rec["output"], ensure_ascii=False)[:8000], "requested_at": at, "gold_run_id": run_id,
            "dt": at.astimezone(UTC).strftime("%Y-%m-%d"), "temperature": None, "reasoning_effort": None,
            "finish_reason": None, "native_finish_reason": None, "batch_size": None, "version": version}


def load_done(catalog, env, version: str) -> set[tuple[str, str]]:
    """Gold 의 (공고번호, input_hash) ok 행."""
    from pyiceberg.expressions import And, EqualTo

    from rebom.common import gold_catalog as gc

    rows = catalog.load_table(env.table(gc.INFERENCE_LOG_TABLE)).scan(
        row_filter=And(And(EqualTo("task", TASK), EqualTo("version", version)), EqualTo("status", "ok")),
        selected_fields=("subject_key", "input_hash")).to_arrow().to_pylist()
    return {(r["subject_key"], r["input_hash"]) for r in rows}


def load_outputs(catalog, env, version: str) -> dict[tuple[str, str], dict]:
    """Gold 의 (공고번호, input_hash) ok 행 → LLM 출력. 카드 조립에 쓴다."""
    from pyiceberg.expressions import And, EqualTo

    from rebom.common import gold_catalog as gc

    rows = catalog.load_table(env.table(gc.INFERENCE_LOG_TABLE)).scan(
        row_filter=And(And(EqualTo("task", TASK), EqualTo("version", version)), EqualTo("status", "ok")),
        selected_fields=("subject_key", "input_hash", "detail")).to_arrow().to_pylist()
    return {(r["subject_key"], r["input_hash"]): json.loads(r["detail"])["output"] for r in rows if r.get("detail")}


KEY_ENV = "OPENROUTER_KEY_TEXT_CARD"  # 역할별 키(.env.example)
# 서버(파드·운영 PC)는 Secrets Manager 에서 읽는다. Gemini 임베딩 키(rebom/<stage>/embed/gemini_api_key)와 같은 자리·규칙
SECRET_NAME = "embed/haiku-5.5"
SECRET_FIELDS = (KEY_ENV, "OPENROUTER_API_KEY", "api_key", "key")


def _secret_value(raw: str) -> str | None:
    """시크릿 문자열 → 키. JSON 이면 SECRET_FIELDS 중 처음 있는 필드, 필드가 하나뿐이면 그 값, JSON 이 아니면 값 자체."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw.strip() or None
    if isinstance(data, str):
        return data.strip() or None
    if isinstance(data, dict):
        found = next((str(data[f]).strip() for f in SECRET_FIELDS if data.get(f)), None)
        if found is None and len(data) == 1:
            found = str(next(iter(data.values())) or "").strip() or None
        return found
    return None


def ensure_key(key_env: str = KEY_ENV) -> None:
    """환경 변수 → 레포 .env → Secrets Manager(REBOM_TEXT_CARD_SECRET_ID, 기본 rebom/<stage>/embed/haiku-5.5) 순서.
    찾은 키는 이 프로세스의 환경 변수에만 둔다(출력·저장하지 않음)."""
    import os

    if os.environ.get(key_env):
        return
    try:
        from dotenv import dotenv_values

        from rebom.embedding.gemini import REPO_ROOT

        found = dotenv_values(REPO_ROOT / ".env").get(key_env)
    except ImportError:
        found = None
    if not found:
        import boto3

        from rebom.common.secret_names import secret_id as _secret_id

        secret_id = _secret_id(SECRET_NAME, "REBOM_TEXT_CARD_SECRET_ID")
        region = os.environ.get("AWS_DEFAULT_REGION", "ap-northeast-2")
        try:
            raw = boto3.client("secretsmanager", region_name=region).get_secret_value(SecretId=secret_id)["SecretString"]
        except Exception as exc:  # noqa: BLE001 - 자격증명 만료·권한 없음 등을 한 메시지로
            raise RuntimeError(f"Secrets Manager {secret_id} 를 읽지 못했습니다: {type(exc).__name__}") from exc
        found = _secret_value(raw)
    if not found:
        raise RuntimeError(f"{key_env} 가 없습니다. .env 또는 Secrets Manager(REBOM_TEXT_CARD_SECRET_ID)를 확인해 주세요.")
    os.environ[key_env] = found


class Writer:
    """LLM 호출 하나(스레드마다 하나). Haiku 5.5 는 temperature 를 보내면 거절하므로 보내지 않는다."""

    def __init__(self, key_env: str = KEY_ENV, prompt: Prompt = DOG):
        from rebom.common.openrouter import OpenRouterClient

        self.prompt = prompt
        ensure_key(key_env)
        self._chat = OpenRouterClient(key_env, app_name="rebom-text-card", timeout=30.0, max_retries=2).chat

    def write(self, no: str, payload: Mapping[str, str]) -> dict[str, Any]:
        from rebom.common.openrouter import ChatRequest

        at = datetime.now(UTC)
        r = self._chat(ChatRequest(model=MODEL, provider=PROVIDER, system=self.prompt.system,
                                   prompt=json.dumps(payload, ensure_ascii=False), schema=dict(self.prompt.output_schema),
                                   schema_name=self.prompt.schema_name, reasoning_effort=None))
        return {"no": no, "input_sha256": input_hash(payload), "prompt_version": self.prompt.label, "model": r.response_model,
                "input": dict(payload), "output": r.json(), "cost": r.cost_usd,
                "tokens": [r.prompt_tokens, r.completion_tokens], "ms": r.latency_ms, "request_id": r.request_id,
                "requested_at": at.isoformat()}


def generate(payloads: Mapping[str, Mapping[str, str]], *, workers: int = 8, key_env: str = KEY_ENV,
             prompt: Prompt = DOG) -> tuple[list[dict], dict[str, str]]:
    """공고 → 입력 중 부를 것만 넘긴다(plan). (기록, 실패 공고 → 오류 이름). 한 건 실패는 다음 실행이 다시 부른다."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    local = threading.local()

    def one(no):
        if not hasattr(local, "w"):
            local.w = Writer(key_env, prompt)
        rec = local.w.write(no, payloads[no])
        why = check_record(rec, prompt)
        if why:
            raise ValueError(why)
        return rec

    records, failed = [], {}
    with ThreadPoolExecutor(max(1, workers)) as ex:
        futs = {ex.submit(one, no): no for no in payloads}
        for fut in as_completed(futs):
            try:
                records.append(fut.result())
            except Exception as exc:  # noqa: BLE001 - 실패 공고는 카드 없이 넘어가고 다음 실행이 다시 부른다
                failed[futs[fut]] = type(exc).__name__
    return records, failed


def write_gold(catalog, env, version: str, records: list[dict], run_id: str) -> None:
    from rebom.common import gold_catalog as gc
    from rebom.embedding.gold_store import table_arrow

    if not records:
        return
    ts = datetime.now(UTC)
    inf = catalog.load_table(env.table(gc.INFERENCE_LOG_TABLE))
    req = catalog.load_table(env.table(gc.REQUEST_LOG_TABLE))
    for i in range(0, len(records), 2000):
        chunk = records[i:i + 2000]
        req.append(table_arrow(req, [request_row(r, version, run_id, ts) for r in chunk]))
        inf.upsert(table_arrow(inf, [inference_row(r, version, run_id, ts) for r in chunk]),
                   join_cols=list(gc.INFERENCE_LOG_KEYS))


def read_records(path: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                out[rec["no"]] = rec  # 나중 줄이 이긴다(같은 공고를 다시 부른 경우)
    return out


def cmd_import(args) -> int:
    from rebom.common import gold_catalog as gc
    from rebom.common.gold_version_registry import verify_runtime_config

    recs = read_records(args.file)
    bad: dict[str, int] = {}
    good = []
    for rec in recs.values():
        why = check_record(rec)
        if why:
            bad[why] = bad.get(why, 0) + 1
        else:
            good.append(rec)
    print(f"파일 {len(recs)}건 · 옮길 수 있음 {len(good)} · 제외 {bad or '없음'}")
    from rebom.storage.silver.aws_catalog import get_aws_catalog

    env = gc.get_gold_environment(args.env)
    catalog = get_aws_catalog(profile=args.profile)
    verify_runtime_config(catalog, env, TASK, args.version, config())  # 등록 안 됐거나 프롬프트가 다르면 여기서 멈춤
    done = load_done(catalog, env, args.version)
    todo = [r for r in good if (r["no"], r["input_sha256"]) not in done]
    print(f"Gold {args.env} {args.version}: 이미 있음 {len(good) - len(todo)} · 새로 넣을 것 {len(todo)}")
    if not args.write or not todo:
        print("미리보기만 했습니다 (--write 로 기록)." if not args.write else "넣을 것이 없습니다.")
        return 0
    run_id = f"text-card-import-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    write_gold(catalog, env, args.version, todo, run_id)
    print(f"기록함: gold_run_id {run_id}")
    return 0


def cmd_generate(args) -> int:
    """Silver 보호중 공고 + Gold 성격 태그 → 입력(text_batch.card_inputs, 서버 임베딩과 같은 입력) → Gold 에 없는 공고만 부름."""
    from pyiceberg.expressions import EqualTo, In

    from rebom.common import gold_catalog as gc
    from rebom.common.gold_version_registry import verify_runtime_config
    from rebom.embedding import text_batch
    from rebom.storage.silver.aws_catalog import get_aws_catalog
    from rebom.storage.silver.environment_config import get_silver_environment

    from rebom.embedding import cat_card

    prompt = cat_card.PROMPTS[args.cat_template] if args.species == "cat" else DOG
    catalog = get_aws_catalog(profile=args.profile)
    gold = gc.get_gold_environment(args.env)
    verify_runtime_config(catalog, gold, TASK, args.version, config(prompt))
    notices = catalog.load_table(get_silver_environment(args.env).notice_table).scan(
        row_filter=EqualTo("status_group", "PROTECTING"),
        selected_fields=("desertion_no", "status_group", "species_name", "special_mark", "sfe_soci", "sfe_health",
                         "info_text"),
    ).to_arrow().to_pylist()
    if args.species in ("dog", "cat"):  # 개 A4(text_card@1) · 고양이 C1(text_card@2) 은 프롬프트·등록 버전이 다르다
        notices = [n for n in notices if text_batch.card_species(n, args.species) and n.get("species_name")]
    versions = {"text_personality": args.tag_version}
    tags = catalog.load_table(gold.table(gc.TAG_TABLE)).scan(
        row_filter=In("task", sorted(versions)),
        selected_fields=("subject_type", "subject_key", "source_hash", "task", "source", "tag_code", "searchable",
                         "prompt_version", "version"),
    ).to_arrow().to_pylist()
    inputs = text_batch.card_inputs(notices, tags, versions, "cat" if args.species == "cat" else "dog")
    done = load_done(catalog, gold, args.version)
    todo = plan(inputs, done)
    print(f"보호중 {len(inputs)} · Gold 에 있음 {len(inputs) - len(todo)} · 부를 것 {len(todo)}"
          f"{f' (이번 {args.limit})' if args.limit and args.limit < len(todo) else ''}")
    if not args.write or not todo:
        print("미리보기만 했습니다 (--write 로 부르고 기록)." if not args.write else "부를 것이 없습니다.")
        return 0
    todo = todo[:args.limit] if args.limit else todo
    run_id = f"text-card-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    total, cost, failed_all = 0, 0.0, {}
    for i in range(0, len(todo), 500):  # 500건씩 부르고 바로 Gold 에 써서, 중간에 멈춰도 다음 실행이 이어 간다
        records, failed = generate({no: inputs[no] for no in todo[i:i + 500]}, workers=args.workers, prompt=prompt)
        write_gold(catalog, gold, args.version, records, run_id)
        total += len(records)
        cost += sum(r.get("cost") or 0 for r in records)
        failed_all.update(failed)
        print(f"  {min(i + 500, len(todo))}/{len(todo)} · 기록 {total} · ${cost:.3f} · 실패 {len(failed_all)}", flush=True)
    print(f"끝: gold_run_id {run_id} · 기록 {total} · ${cost:.3f} · 실패 {len(failed_all)} {sorted(set(failed_all.values()))}")
    return 0 if not failed_all else 1


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m rebom.embedding.card_llm")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("config")
    cp.add_argument("--species", choices=["dog", "cat"], default="dog")
    cp.add_argument("--cat-template", choices=["C1", "C2"], default="C1", help="고양이 프롬프트(C2 = 12-08 원문 성격 구절)")
    p = sub.add_parser("import")
    p.add_argument("--file", required=True)
    p.add_argument("--env", choices=["test", "prod"], required=True)
    p.add_argument("--version", required=True, help="등록된 text_card@N")
    p.add_argument("--profile", default="rebom")
    p.add_argument("--write", action="store_true")
    g = sub.add_parser("generate")
    g.add_argument("--env", choices=["test", "prod"], required=True)
    g.add_argument("--version", required=True, help="등록된 text_card@N")
    g.add_argument("--tag-version", default="text_personality@1")
    g.add_argument("--profile", default="rebom")
    g.add_argument("--limit", type=int, default=0)
    g.add_argument("--workers", type=int, default=8)
    g.add_argument("--species", choices=["dog", "cat"], default="dog")
    g.add_argument("--cat-template", choices=["C1", "C2"], default="C1", help="고양이 프롬프트(C2 = 12-08 원문 성격 구절)")
    g.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "config":
        from rebom.common.gold_version_registry import canonical_config

        from rebom.embedding import cat_card

        canonical, h = canonical_config(config(cat_card.PROMPTS[args.cat_template] if args.species == "cat" else DOG))
        print(canonical)
        print("config_hash", h)
        return 0
    return cmd_generate(args) if args.cmd == "generate" else cmd_import(args)


if __name__ == "__main__":
    raise SystemExit(main())
