"""품종 대화(12-09 2차 방향). 코드만, LLM 없음.

'○○ 알려줘'에 사전처럼 모든 칸을 늘어놓지 않고, 물은 것(aspect)에 맞는 근거만 준다.
- overview: 한 줄 소개(크기·생김새·털)만. 뒤에 '추가로 궁금한 점을 물어보세요.'와 질문 카드가 붙는다(api).
- tips(알아두면 좋은 점) / personality(성격) / 생활 궁합(alone·animals·people·activity·noise) / guide(보호소에 물어볼 질문)
- history(역사·원산지·FCI)와 특정 칸(몸무게·수명 등)은 지금처럼 모든 칸을 준다(fields_for → None).

생활 경향(breed_trends.json): Darwin's Ark 미국 보호자 설문. 20마리 이상 + 99% 범위가 전체 평균을 벗어난 것만 있다.
화면 출처 줄에 '미국에서 진행된 조사라 국내와 다를 수 있음'을 함께 보인다(TREND_NOTE).

생활 정보(profile): 이 대화에서 사용자가 말한 생활(혼자 있는 시간·다른 동물·아이·집·산책·처음 키움)을 말에서 뽑아
기억한다. 대화 원문을 모델에 더 넣지 않고 이 칸만 넘긴다. 범위는 한 대화(세션) 안이다.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from functools import lru_cache
from importlib import resources

Aspect = str  # overview · tips · personality · alone · animals · people · activity · noise · guide · history · field

# 순서가 우선순위다(앞의 것이 먼저 맞으면 그것). 생활 궁합을 성격보다 먼저 본다('고양이랑 지낼 성격이야?' → animals)
ASPECT_WORDS: tuple[tuple[Aspect, str], ...] = (
    ("guide", r"보호소에 (뭘|무엇을|뭐|어떤)|물어볼|물어보면|입양 전에? (뭘|무엇|뭐)"),
    ("history", r"역사|원산지|유래|어디서 (왔|온)|출신|FCI|그룹|분류|인정 품종"),
    ("alone", r"혼자|야근|출근|퇴근|직장|집을 (오래 )?비|분리 ?불안|외로|늦게 (와|들어|퇴근)|맞벌이"),
    ("animals", r"고양이|냥이|다른 (개|강아지|반려)|(강아지|개)(가|를|도|랑|와|하고)? ?(한 마리 더|있어|있는데|키우)|합사|둘째|첫째"),
    ("people", r"손님|낯선|낯가림|아이(가|들|랑|와|하고)|아기|어린|자녀|애들|노인|부모님"),
    ("noise", r"짖|소리|시끄|층간|하울링|이웃"),
    ("activity", r"산책|운동|활동량|에너지|뛰어|놀아 ?줘|체력"),
    ("tips", r"알아두면|알아 ?둘|키울 때|키우기|기를 때|관리|주의|돌봄|손질|미용|털 ?빠|빗질"),
    ("personality", r"성격|성질|기질|순해|순한|온순|사나|얌전|친화|애교"),
)
LIFESTYLE: tuple[Aspect, ...] = ("alone", "animals", "people", "noise", "activity")

# aspect → 쓰는 품종 칸(breed_info.FIELDS 이름). None 이면 모든 칸(지금까지와 같음)
FIELDS: dict[Aspect, tuple[str, ...] | None] = {
    "overview": ("weight", "notice_weight", "height", "heritage_height", "appearance", "coat", "heritage_coat",
                 "nias_summary"),
    "tips": ("care", "coat", "heritage_coat", "temperament", "heritage_temperament"),
    "personality": ("temperament", "heritage_temperament", "nias_summary"),
    "guide": (),
    "history": None,
    "field": None,
    **{a: ("temperament", "heritage_temperament") for a in LIFESTYLE},
}
# aspect → 생활 경향 칸(breed_trends questions 의 이름)
TRENDS: dict[Aspect, tuple[str, ...]] = {
    "tips": ("active", "calm", "recall"),
    "personality": ("stranger_friendly", "stranger_fear", "calm", "dog_play"),
    "alone": ("alone_whine", "damage"),
    "animals": ("cat", "dog_play", "dog_pushy"),
    "people": ("stranger_friendly", "stranger_fear"),
    "noise": ("howl", "noise"),
    "activity": ("active", "calm", "recall"),
}
# 특정 칸을 물으면(몸무게·키·수명) 모든 칸을 주던 지금 동작을 그대로 쓴다
FIELD_WORDS = r"몸무게|무게|kg|킬로|체중|키는|키가|체고|수명|몇 ?살|오래 ?살|얼마나 ?살|크기|덩치"


def aspect_of(message: str) -> Aspect:
    """사용자 말 → 물은 것. 아무것도 맞지 않으면 overview(품종을 통째로 물음)."""
    for aspect, pattern in ASPECT_WORDS:
        if re.search(pattern, message):
            return aspect
    return "field" if re.search(FIELD_WORDS, message) else "overview"


# ───────── 생활 정보(profile) ─────────

PROFILE_WORDS: dict[str, tuple[tuple[str, str], ...]] = {
    "alone": (("혼자 있는 시간이 김", r"야근|늦게 (와|들어|퇴근)|집을 (오래 )?비|맞벌이|출근|직장|혼자 (있는 시간|두는|둬)"),),
    "pets": (("고양이와 함께 삶", r"고양이(를|가|도|랑|와|하고)? ?(키우|있|기르|함께|같이)"),
             ("다른 개와 함께 삶", r"(강아지|개)(를|가|도)? ?(한 마리 )?(더 )?(키우|있|기르)|둘째")),
    "kids": (("집에 아이가 있음", r"아이(가|들이) (있|어려)|아기가 있|어린 (아이|자녀)|자녀"),),
    "home": (("아파트·공동주택", r"아파트|빌라|원룸|오피스텔|공동주택|층간"), ("마당 있는 집", r"마당|주택")),
    "walk": (("산책 시간이 적음", r"산책(을|은|할)? ?(많이 )?(못|어렵|힘들|적|부족)"),),
    "first": (("처음 키움", r"처음 (키|기르|입양)|초보"),),
}


def profile_of(texts: Iterable[str]) -> tuple[str, ...]:
    """이 대화에서 사용자가 한 말들 → 기억할 생활 정보(사람이 읽는 말, 중복 없이 처음 나온 순)."""
    out: list[str] = []
    for text in texts:
        for options in PROFILE_WORDS.values():
            for label, pattern in options:
                if re.search(pattern, text or "") and label not in out:
                    out.append(label)
    return tuple(out)


# profile → 생활 경향을 볼 축(성격·생활 궁합 답에서 사용자가 말한 생활에 맞는 경향을 먼저 준다)
PROFILE_ASPECT = {"혼자 있는 시간이 김": "alone", "고양이와 함께 삶": "animals", "다른 개와 함께 삶": "animals",
                  "집에 아이가 있음": "people", "아파트·공동주택": "noise", "산책 시간이 적음": "activity"}


# ───────── 생활 경향 근거 ─────────

TREND_NOTE = ("미국에서 진행된 보호자 설문이라 국내 반려견과는 다를 수 있어요. "
              "품종은 행동 차이의 약 9%만 설명해요(Morrill 외 2022, Science)")


@lru_cache(maxsize=1)
def trends() -> dict:
    text = resources.files("rebom.serving.chat").joinpath("data/breed_trends.json").read_text(encoding="utf-8")
    return json.loads(text)


Item = tuple[str, str, str | None, str | None, str | None]  # (값, label, 출처, 링크, 출처 줄 설명)


def trend_evidence(name: str, keys: Iterable[str], prefix: str = "") -> dict[str, Item]:
    """품종의 생활 경향 근거. 자료에 없는 품종·칸은 넣지 않는다(말할 것이 없으면 말하지 않는다)."""
    data = trends()
    own = data["breeds"].get(name, {})
    out: dict[str, Item] = {}
    for key in dict.fromkeys(keys):
        t = own.get(key)
        if not t:
            continue
        q = data["questions"][key]
        word = "많은" if t["dir"] == "more" else "적은"
        out[f"{prefix}breedinfo.trend_{key}"] = (
            f"{name} 미국 보호자 설문: '{q['behavior']}'이라는 응답이 다른 품종보다 {word} 편 "
            f"({name} {t['n']}마리 중 {t['pct']}%, 전체 {q['overall_pct']}%) (출처 {data['source']})",
            "품종 자료", data["source"], data["url"], TREND_NOTE)
    return out


# ───────── 안내 근거 ─────────

GUIDE_QUESTIONS = ("보호소에 물어보면 좋은 질문(Re:봄 안내): 혼자 두었을 때 짖거나 불안해했나요? / "
                   "다른 개·고양이와 같은 공간에서 지낸 적이 있나요? / 산책은 하루에 얼마나 했고, 줄을 당기나요? / "
                   "처음 보는 사람이나 아이를 만났을 때 어땠나요? / 배변은 어디서 하나요?")
EDU_URL = "https://apms.epis.or.kr/home/kor/main.do"
GUIDE_EDU = ("동물사랑배움터 '반려견 입양 전 교육': 누구나 회원가입 후 온라인으로 들을 수 있는 3차시 교육으로, "
             "입양 전 마음가짐·사회화 교육(짖음 등 행동)·건강 관리를 다룸 (출처 동물사랑배움터)")


def guide_evidence(prefix: str = "", *, edu: bool = False) -> dict[str, Item]:
    """보호소에 물어볼 질문. edu: 입양 전 교육 안내도(처음 키운다고 했거나 보호소 질문을 물었을 때)."""
    out: dict[str, Item] = {f"{prefix}breedinfo.guide_questions": (GUIDE_QUESTIONS, "품종 자료", None, None, None)}
    if edu:
        out[f"{prefix}breedinfo.guide_edu"] = (GUIDE_EDU, "품종 자료", "동물사랑배움터", EDU_URL, None)
    return out


def bare(evidence_id: str) -> str:
    """'b1.breedinfo.temperament' → 'breedinfo.temperament'(두 품종 접두어를 뗀다)."""
    i = evidence_id.find("breedinfo.")
    return evidence_id[i:] if i >= 0 else evidence_id


def said_texts(answers: Iterable[list[dict]], ids: Iterable[str]) -> tuple[str, ...]:
    """앞 턴 답 가운데 ids(이번에 다시 주는 이미 말한 근거)를 단 문장. 답 프롬프트에 넣어 같은 말을 되풀이하지 않게 한다."""
    want = {bare(i) for i in ids}
    return tuple(dict.fromkeys(s["text"] for answer in answers for s in answer or ()
                               if want & {bare(i) for i in s.get("evidence") or ()}))


NOTED = "말씀해 주신 생활({items})은 이 대화 동안 기억해 두고 답에 반영할게요. 궁금한 품종이나 보고 있는 아이에 대해 물어보세요."


def said_ids(answers: Iterable[list[dict]]) -> set[str]:
    """앞 턴 답에서 이미 말한 근거 ID. 같은 근거는 한 대화에서 한 번만 자세히 말한다."""
    return {i for answer in answers for s in answer or () for i in s.get("evidence") or ()}

