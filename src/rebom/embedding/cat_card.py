"""고양이 글 카드 C1 (12-06 사용자 확정).

카드 = 털색(코드, cat_color) + 성격(태그 + LLM 이 특이사항에서 뽑은 성격 말). 성격이 없으면 털색만.
건강·생김새·특징은 카드에 넣지 않는다(12-06 사용자 확정). LLM 은 여러 칸을 뽑지만 카드는 personality 만 쓴다.
필터로 거는 것은 카드에 넣지 않는다: 품종·성별·중성화·지역·사진 태그(털 길이·눈매)·나이(아기 고양이 ≤1살 / 성묘 2~7 / 노묘 ≥8,
검색할 때 올해−출생연도로 계산하므로 해가 바뀌어도 카드를 다시 만들 필요가 없다).
고양이는 털색 계열 필터를 쓰지 않고 털색을 카드 글로만 찾는다(치즈·고등어·삼색처럼 색+무늬로 부르기 때문).
빼는 것: 몸무게(공고 당시 값, 장기 보호가 많아 지금과 다름), 개월 수, 어미 잃은 새끼·구조 경위.

LLM 출력 스키마·호출·Gold 기록은 개(A4)와 같은 코드(card_llm)를 쓰고 프롬프트만 다르다(card_llm.Prompt, 등록 버전도 따로).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from rebom.embedding import card_llm, cat_color

PROMPT_LABEL = "card-c1-llm-v1"
INPUT_RULE = "c1-input-v1: 특징·사회성·건강·성격 태그, 빈 칸 뺌, 관리번호 지움, 전화번호 [번호] (a4-input-v1 과 같은 입력)"

SYSTEM = """유기묘(고양이) 입양 공고의 자유 글(특징·사회성·건강)을 검색 카드용으로 정리한다.
카드는 사용자가 쓴 문장과 임베딩 유사도로 비교된다. 필터(품종·성별·중성화·나이·지역)는 따로 걸리고,
털색은 코드가 공고 칸에서 따로 붙이므로 카드에 넣지 않는다.

원칙
1. 입력 글에 있는 사실만 쓴다. 새 사실을 만들거나 짐작하지 않는다. 뜻이 유지되는 선에서 표현만 짧게 다듬는다.
2. 나쁜 사실(사나움, 하악질, 입질, 경계, 질병, 상처, 치료 필요)은 순하게 고치지 않고 뜻 그대로 남긴다.
3. 부정문은 원래 뜻 안에서만 긍정으로 바꾼다. 예: '경계심이 없으며' → '낯선 사람에게도 편안함'.
   뜻이 애매하면 바꾸지 말고 빼서 dropped 에 no_info 로 남긴다. 바꾼 것은 rewritten 에 {from: 원문, to: 바꾼 말}로 남긴다.
4. '귀여운', '개냥이', '아깽이 같은 애교'처럼 공고 원문에 있는 느낌 말은 남긴다(personality 또는 other). 원문에 없는 느낌 말은 만들지 않는다.
   '개냥이'는 그대로 personality 에 쓴다.
5. 입력의 '성격 태그'는 카드에 따로 붙는다. 같은 뜻의 말(예: 태그 '순함'과 '순한', '온순함')은 personality 에 다시 쓰지 않는다.
   태그와 다른 행동·성격 말(사람을 잘 따름, 골골송, 꾹꾹이, 무릎에 올라옴, 안기는 것을 좋아함, 하악질, 숨어 있음, 화장실 잘 가림 등)은 personality 에 쓴다.

칸
- personality: 성격·행동 말. 짧은 명사구로 (예: 사람을 잘 따름, 개냥이, 애교 많음, 낯가림 조금, 하악질 있음)
- appearance: 생김새 말. 몸 일부의 무늬·생김새 (예: 코에 까만 점, 오드아이, 꼬리가 짧음, 발이 흰색).
  몸 전체 털색이나 무늬 이름만 말하는 것(예: '치즈', '고등어', '삼색', '검정+흰', '갈+검+흰', '흰색 고양이')은 카드에 털색이 따로 있으므로 dropped(duplicate)
- health_level: 건강 단계 하나
  good: '건강 양호', '양호', '건강함', '잘 먹음'처럼 건강하다고 분명히 쓴 것
  seems: '건강상 큰 문제는 없어 보입니다'처럼 보호소가 '~없어 보인다'고 쓴 것 (보호소 상투 문구 포함)
  recovered: '치료 완료', '완치', '다 나음'이라고 적힌 것만. 치료 중이거나 끝났는지 모르면 sick
  sick: 지금의 질병·상처·치료 중·치료 필요, 양성 판정, 기력 없음·탈수·기립 불능 (예: 허피스, 범백, 구내염, 결막염, 호흡기질환, 곰팡이, 귀진드기, 눈곱, 콧물, 뒷다리 부상)
  none: 건강 언급이 없거나 '특이사항 없음', '이상 없음', '해당없음'처럼 건강인지 알 수 없는 것
  여러 개면 sick > recovered > good > seems > none 순으로 하나만
- health: 건강 문장. recovered 면 병 이름과 '치료 완료'를 남긴다(예: 허피스 치료 완료). sick 이면 원문 뜻 그대로 병 이름을 남긴다(예: 결막염, 호흡기질환, 뒷다리 부상).
  good·seems 는 '건강 양호'·'건강해 보임' 같은 단계 말을 쓰지 않는다(코드가 붙인다). 그 밖의 건강 사실(예: 잘 먹음)만
- other: 위에 안 들어가는 입양에 의미 있는 특징 (예: 다른 고양이와 잘 지냄, 장난감을 좋아함). 없으면 빈 목록
- dropped: 카드에서 뺀 조각과 이유
  filter_item: 품종(한국 고양이, 코숏, 믹스묘 등)·성별(암컷·수컷)·중성화(TNR 귀 컷팅 포함)·체중·털색·무늬 이름
  rescue_info: 구조 경위·구조 장소·주소·무리 수(예: 5마리 함께 구조, 형제와 입소)·어미 잃음·자묘·수유 필요·인공수유·젖병·박스 유기·유기묘·부상묘처럼 구조·돌봄 상황을 부르는 말
  admin: 칩 있음·없음, 관리번호(예: 1627호, [관리번호447]), 연락처, 날짜 기록, 이송 기관
  promo: 입양 홍보 문구(많은 관심 바랍니다, 가족을 찾아요)
  status: 진행 상태(입양처 있음, 공고 중 입양 가능)
  no_info: 특이사항 없음, 이상 없음, 해당없음, '.', 뜻이 애매해 바꾸지 않은 부정문
  number_noise: 숫자만 있는 칸
  duplicate: 다른 칸이나 털색과 같은 말의 반복
  age: 나이·개월 수·주령·일령·추정 나이(예: 생후 3개월, 40일령, 5주추정, 3y). 나이는 필터가 따로 있다

출력은 JSON 하나. 모든 말은 한국어, 원문 표현을 최대한 살린다.
"""

CAT = card_llm.Prompt(PROMPT_LABEL, SYSTEM, INPUT_RULE, "card_c1")


def config() -> dict[str, Any]:
    """gold_version_registry 에 고양이 text_card@N 으로 등록할 설정 (개 A4 의 text_card@1 과 다른 버전)."""
    return card_llm.config(CAT)


# 성격 태그 → 같은 뜻으로 시작하는 LLM 말의 앞부분. '경계' 태그가 있으면 '경계심 있음'·'경계 심함'을 빼고,
# '겁많음' 태그가 있으면 '겁이 많음'·'겁 많음'을 뺀다 (12-07 표본: '경계, 경계심 있음'). 뜻이 다른 말(사람을 좋아함)은 남긴다
TAG_PREFIXES: dict[str, tuple[str, ...]] = {
    "순함": ("순함", "순한", "순하", "온순"), "친화적": ("친화",), "겁많음": ("겁",), "경계": ("경계",),
    "활발": ("활발",), "사나움": ("사나", "공격"), "예민": ("예민",), "호기심": ("호기심",),
}


def dedupe_personality(tags: Iterable[str], phrases: Iterable[str]) -> list[str]:
    """개와 같은 중복 제거(card_llm.dedupe_personality) + 태그와 같은 뜻으로 시작하는 말 제거. 고양이 카드만 쓴다."""
    prefixes = tuple(p for t in tags for p in TAG_PREFIXES.get(t, ()))
    kept = card_llm.dedupe_personality(tags, phrases)
    return [p for p in kept if not "".join(str(p).split()).startswith(prefixes)]


def card_text(row: Mapping[str, Any], personality_labels: Iterable[str], output: Mapping[str, Any]) -> str:
    """Silver 공고 행 + 성격 태그 이름 + LLM 출력 → C1 카드 글. 털색과 성격만(성격이 없으면 털색만, 12-06 사용자 확정).
    예: '털색: 치즈(노란색·흰색). 성격: 순함, 사람을 잘 따름, 개냥이.'"""
    tags = list(personality_labels)
    parts = []
    color = cat_color.phrase(row.get("color_raw"), row.get("color_pattern"))
    if color:
        parts.append(f"털색: {color}")
    personality = list(dict.fromkeys(tags + dedupe_personality(tags, output.get("personality") or [])))
    if personality:
        parts.append("성격: " + ", ".join(personality))
    return ". ".join(parts) + "." if parts else ""
