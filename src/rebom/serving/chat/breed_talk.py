"""품종 대화(12-09 2차 방향). 코드만, LLM 없음.

'○○ 알려줘'에 사전처럼 모든 칸을 늘어놓지 않고, 물은 것(aspect)에 맞는 근거만 준다.
- overview('○○ 알려줘'): 품종 정보(FCI 분류·표준, 국가유산 지정) + 품종 크기. 뒤에 '추가로 궁금한 점을 물어보세요.'와
  질문 카드가 붙는다(api).
- tips(품종 특징: 외모·털·기를 때 알아 둘 점) / personality(품종 성격) / more('추가 정보': 아직 말하지 않은 특징·성격)
- 생활 궁합(alone·animals·people·activity·noise) / guide(보호소에 물어볼 질문)
- history(역사·원산지)와 특정 칸(몸무게·수명 등)은 지금처럼 모든 칸을 준다(fields_for → None).
12-09 dev 사용 뒤 고침: '특징'을 물어도 크기 한 줄이 나왔고, 생활 경향이 '그래서?' 없이 경향만 말했다.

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

Aspect = str  # overview · tips · personality · more · health · alone · animals · people · activity · noise · guide · history · field

# 순서가 우선순위다(앞의 것이 먼저 맞으면 그것). 생활 궁합을 성격보다 먼저 본다('고양이랑 지낼 성격이야?' → animals)
ASPECT_WORDS: tuple[tuple[Aspect, str], ...] = (
    ("guide", r"보호소에 (뭘|무엇을|뭐|어떤)|물어볼|물어보면|입양 전에? (뭘|무엇|뭐)"),
    ("history", r"역사|원산지|유래|어디서 (왔|온)|출신|FCI|그룹|분류|인정 품종"),
    ("alone", r"혼자|야근|출근|퇴근|직장|집을 (오래 )?비|분리 ?불안|외로|늦게 (와|들어|퇴근)|맞벌이"),
    ("animals", r"고양이|냥이|다른 (개|강아지|반려)|(강아지|개)(가|를|도|랑|와|하고)? ?(한 마리 더|있어|있는데|키우)|합사|둘째|첫째"),
    ("people", r"손님|낯선|낯가림|아이(가|들|랑|와|하고)|아기|어린|자녀|애들|노인|부모님"),
    ("noise", r"짖|소리|시끄|층간|하울링|이웃"),
    ("activity", r"산책|운동|활동량|에너지|뛰어|놀아 ?줘|체력"),
    # 건강(12-09 고양이 정리): 고양이는 OMIA 유전 질환 기록, 강아지는 자료가 없어 '자료에 없어요' + 보호소 질문
    ("health", r"건강|질환|질병|유전|병원|아프|아파|취약|약한 ?(곳|부분|편)"),
    ("more", r"추가(적인|로|의)? ?(정보|내용|특징)|더 (알려|자세히|궁금|있)|자세(히|한)|다른 정보|그 ?밖의?|나머지"),
    ("tips", r"특징|특성|생김새|외모|외형|모습|어떻게 생|알아두면|알아 ?둘|키울 때|키우기|기를 때|관리|주의|돌봄|손질|미용|"
             r"털|빗질"),
    ("personality", r"성격|성질|기질|성향|순해|순한|온순|사나|얌전|친화|애교"),
)
LIFESTYLE: tuple[Aspect, ...] = ("alone", "animals", "people", "noise", "activity")

# aspect → 쓰는 품종 칸(breed_info.FIELDS 이름). None 이면 모든 칸(지금까지와 같음)
FIELDS: dict[Aspect, tuple[str, ...] | None] = {
    # 품종 정보 + 품종 크기. 보호 공고 몸무게는 대표 몸무게가 없을 때만 남긴다(api.topic_evidence)
    "overview": ("fci_group", "fci_standard", "heritage", "weight", "height", "heritage_height", "notice_weight"),
    "tips": ("appearance", "coat", "heritage_coat", "care"),
    # 성격 칸이 둘 다 없으면 품종 해설(nias_summary)을 쓴다(api.topic_evidence)
    "personality": ("temperament", "heritage_temperament"),
    "more": ("appearance", "coat", "heritage_coat", "care", "temperament", "heritage_temperament", "nias_summary"),
    "health": (),  # 강아지 품종 자료에는 건강 칸이 없다
    "guide": (),
    "history": None,
    "field": None,
    **{a: ("temperament", "heritage_temperament") for a in LIFESTYLE},
}
# 고양이(cat_breed_info 칸). 강아지와 같은 틀: 개요 = 인정 단체(FIFe·CFA) + 체격, 특징 = 털·돌봄, 성격, 건강 = 유전 질환 기록,
# 역사·원산지 = 원산지 + 인정. 특정 칸(몸무게·수명)은 모든 칸
CAT_FIELDS: dict[Aspect, tuple[str, ...] | None] = {
    "overview": ("fife", "cfa", "build", "weight"),
    "tips": ("coat", "care"),
    "personality": ("temperament",),
    "more": ("coat", "care", "temperament"),
    "health": ("genetic",),
    "guide": (),
    "history": ("origin", "fife", "cfa"),
    "field": None,
    **{a: ("temperament",) for a in LIFESTYLE},
}
# aspect → 생활 경향 칸(breed_trends questions 의 이름). 생활 궁합을 물었을 때만 쓴다: 특징·성격 답에 경향만 붙이면
# '그래서 어떻다는 거지?'가 남았다(12-09 사용 뒤)
TRENDS: dict[Aspect, tuple[str, ...]] = {
    "alone": ("alone_whine", "damage"),
    "animals": ("cat", "dog_play", "dog_pushy"),
    "people": ("stranger_friendly", "stranger_fear"),
    "noise": ("howl", "noise"),
    "activity": ("active", "calm", "recall"),
}
# 특정 칸을 물으면(몸무게·키·수명) 모든 칸을 주던 지금 동작을 그대로 쓴다
FIELD_WORDS = r"몸무게|무게|kg|킬로|체중|키는|키가|체고|수명|몇 ?살|오래 ?살|얼마나 ?살|크기|덩치"


# 고양이 품종을 물을 때는 '고양이'라는 말이 품종 이야기라 다른 동물(animals)로 보지 않는다('페르시안은 어떤 고양이야?').
# 다른 고양이·개와 함께 사는 이야기만 animals
CAT_ANIMALS = (r"다른 (고양이|냥이|개|강아지|반려)|(고양이|냥이|개|강아지)(가|를|도|랑|와|하고)? ?(한 마리 더|있어|있는데|키우)"
               r"|합사|둘째|첫째")


def aspect_of(message: str, cat: bool = False) -> Aspect:
    """사용자 말 → 물은 것. 아무것도 맞지 않으면 overview(품종을 통째로 물음).
    특징과 성격을 함께 물으면('성격이나 특징') more. cat: 고양이 품종 대화(api.gather_cat_breed)."""
    words = dict(ASPECT_WORDS) | ({"animals": CAT_ANIMALS} if cat else {})
    if re.search(words["tips"], message) and re.search(words["personality"], message) \
            and not any(re.search(words[a], message) for a in ("guide", "history", *LIFESTYLE)):
        return "more"
    for aspect, _ in ASPECT_WORDS:
        if re.search(words[aspect], message):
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

# 생활 경향의 '그래서': 경향만 말하면 사용자가 무엇을 보면 되는지 남지 않았다(12-09). 설문 결과가 아니라 Re:봄 안내이고,
# 맞는다·안 맞는다고 단정하지 않으며 확인할 것(보호소에 물을 것)으로 잇는다. (많은 편일 때, 적은 편일 때)
TREND_ADVICE: dict[str, tuple[str, str]] = {
    "alone_whine": ("혼자 있는 시간이 길다면 혼자 있을 때 낑낑대거나 불안해하지 않는지 보호소에 꼭 확인해 보세요.",
                    "혼자 있는 시간이 긴 집이라도 상대적으로 부담이 덜할 수 있어요. 그래도 혼자 있을 때 모습은 보호소에 확인해 보세요."),
    "damage": ("혼자 둘 때 문이나 물건을 망가뜨리지 않는지 보호소에 확인해 보세요.",
               "혼자 둘 때 물건을 망가뜨리는 걱정은 상대적으로 덜할 수 있어요."),
    "active": ("하루 산책·놀이 시간을 넉넉히 낼 수 있는지 먼저 생각해 보면 좋아요.",
               "산책·놀이 시간이 아주 길지 않아도 상대적으로 부담이 덜할 수 있어요. 아이마다 다르니 하루 산책량은 보호소에 물어보세요."),
    "calm": ("조용한 실내 생활을 바란다면 참고할 만해요. 실제 모습은 보호소에 확인해 보세요.",
             "집 안에서도 놀이·활동 시간을 챙겨 줄 수 있는지 생각해 보면 좋아요."),
    "cat": ("고양이와 함께 산다면 고양이와 지낸 적이 있는지, 그때 어땠는지 보호소에 꼭 확인해 보세요.",
            "고양이와 함께 사는 집이라도 상대적으로 부담이 덜할 수 있어요. 그래도 고양이와 지낸 적이 있는지는 보호소에 확인해 보세요."),
    "dog_play": ("다른 개와 함께 지내거나 산책 친구를 만들기가 상대적으로 수월할 수 있어요.",
                 "다른 개를 키우고 있다면 다른 개와 지낸 적이 있는지 보호소에 확인해 보세요."),
    "dog_pushy": ("다른 개를 키우고 있다면 첫 만남을 천천히 하고, 다른 개와 지낼 때 모습을 보호소에 확인해 보세요.",
                  "다른 개와 함께 사는 집이라도 상대적으로 부담이 덜할 수 있어요."),
    "stranger_friendly": ("손님이 자주 오는 집이라도 상대적으로 부담이 덜할 수 있어요.",
                          "손님이 자주 온다면 처음 보는 사람을 만났을 때 어땠는지 보호소에 확인해 보세요."),
    "stranger_fear": ("손님이 자주 온다면 처음 보는 사람을 만났을 때 어땠는지 보호소에 확인해 보세요.",
                      "손님이 자주 오는 집이라도 상대적으로 부담이 덜할 수 있어요."),
    "noise": ("아파트처럼 생활 소음이 많은 곳이라면 소리에 어떻게 반응하는지 보호소에 확인해 보세요.",
              "생활 소음이 많은 곳이라도 상대적으로 부담이 덜할 수 있어요."),
    "howl": ("아파트·공동주택이라면 짖음이나 하울링이 있었는지 보호소에 확인해 보세요.",
             "소리 걱정이 있는 공동주택이라도 상대적으로 부담이 덜할 수 있어요."),
    "recall": ("산책 훈련이 상대적으로 수월할 수 있어요. 그래도 산책할 때 목줄은 꼭 해 주세요.",
               "산책할 때는 목줄을 꼭 하고, 불렀을 때 오는 연습이 필요할 수 있어요."),
}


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
        advice = TREND_ADVICE[key][0 if t["dir"] == "more" else 1]
        out[f"{prefix}breedinfo.trend_{key}"] = (
            f"{name} 미국 보호자 설문: '{q['behavior']}'이라는 응답이 다른 품종보다 {word} 편 "
            f"({name} {t['n']}마리 중 {t['pct']}%, 전체 {q['overall_pct']}%) (출처 {data['source']}) "
            f"→ 그래서(Re:봄 안내): {advice}",
            "품종 자료", data["source"], data["url"], TREND_NOTE)
    return out


# ───────── 안내 근거 ─────────

# 보호소에 물어볼 질문: 물은 것에 맞는 두 개만(12-09: 다섯 개를 늘어놓으면 길고, 특징을 물었는데 산책 질문이 나왔다).
# 특징·성격 자료가 없는 품종도 그 주제로 보호소에 물을 질문을 남긴다
GUIDE_BY_ASPECT: dict[Aspect, tuple[str, str]] = {
    "alone": ("혼자 두었을 때 짖거나 불안해했나요?", "혼자 있을 때 물건을 망가뜨리거나 배변 실수를 하나요?"),
    "animals": ("다른 개·고양이와 같은 공간에서 지낸 적이 있나요?", "다른 동물을 만났을 때 어떻게 반응하나요?"),
    "people": ("처음 보는 사람이나 아이를 만났을 때 어땠나요?", "손님이 오면 짖거나 숨지는 않나요?"),
    "noise": ("짖거나 하울링이 있어 아파트에서 지내기 어렵지는 않나요?", "초인종이나 바깥 소리에 많이 짖나요?"),
    "activity": ("하루 산책량이나 활동량은 어떤가요?", "산책할 때 줄을 당기나요?"),
    "tips": ("짖거나 하울링이 있어 아파트에서 지내기 어렵지는 않나요?", "털갈이가 심하거나 털 손질을 자주 해야 하나요?"),
    "personality": ("하루 산책량이나 활동량은 어떤가요?", "사람을 좋아하고 잘 따르나요?"),
    "more": ("털갈이가 심하거나 털 손질을 자주 해야 하나요?", "사람을 좋아하고 잘 따르나요?"),
}
GUIDE_BY_ASPECT["health"] = ("건강검진이나 예방접종 기록이 있나요?", "앓고 있거나 치료 중인 질환이 있나요?")
GUIDE_DEFAULT = ("혼자 두었을 때 짖거나 불안해했나요?", "사람을 좋아하고 잘 따르나요?")
# 고양이(12-09): 짖음·산책 대신 울음·화장실·놀이·스크래처
CAT_GUIDE_BY_ASPECT: dict[Aspect, tuple[str, str]] = {
    "alone": ("혼자 있을 때 많이 울거나 불안해했나요?", "혼자 있을 때 물건을 망가뜨리거나 화장실 실수를 하나요?"),
    "animals": ("다른 고양이·개와 같은 공간에서 지낸 적이 있나요?", "다른 동물을 만났을 때 어떻게 반응하나요?"),
    "people": ("처음 보는 사람이나 아이를 만났을 때 어땠나요?", "손님이 오면 숨거나 경계하나요?"),
    "noise": ("밤에 많이 울거나 큰 소리를 내나요?", "초인종이나 바깥 소리에 많이 놀라나요?"),
    "activity": ("하루에 놀이·활동은 얼마나 하나요?", "캣타워나 스크래처를 잘 쓰나요?"),
    "tips": ("털이 많이 빠지거나 빗질을 자주 해야 하나요?", "화장실(모래)은 잘 가리나요?"),
    "personality": ("사람을 좋아하고 잘 따르나요?", "안기거나 만지는 것을 좋아하나요?"),
    "more": ("털이 많이 빠지거나 빗질을 자주 해야 하나요?", "사람을 좋아하고 잘 따르나요?"),
    "health": ("건강검진이나 예방접종 기록이 있나요?", "앓고 있거나 치료 중인 질환이 있나요?"),
}
CAT_GUIDE_DEFAULT = ("사람을 좋아하고 잘 따르나요?", "화장실(모래)은 잘 가리나요?")


def guide_questions(aspect: Aspect | None = None, profile: Iterable[str] = (), cat: bool = False) -> tuple[str, ...]:
    """물은 것에 맞는 질문 두 개. 보호소 질문 자체를 물으면 이 대화의 생활 정보에 닿는 것부터."""
    table, default = (CAT_GUIDE_BY_ASPECT, CAT_GUIDE_DEFAULT) if cat else (GUIDE_BY_ASPECT, GUIDE_DEFAULT)
    if aspect in table:
        return table[aspect]
    picks = [table[PROFILE_ASPECT[x]][0] for x in profile if x in PROFILE_ASPECT]
    return tuple(dict.fromkeys([*picks, *default]))[:2]


EDU_URL = "https://apms.epis.or.kr/home/kor/main.do"
GUIDE_EDU = ("동물사랑배움터 '반려견 입양 전 교육': 누구나 회원가입 후 온라인으로 들을 수 있는 3차시 교육으로, "
             "입양 전 마음가짐·사회화 교육(짖음 등 행동)·건강 관리를 다룸 (출처 동물사랑배움터)")
CAT_EDU_URL = "https://apms.epis.or.kr/home/kor/learn/online/view.do?menuPos=5&idx=303"  # 입양 안내 페이지 03단계 버튼과 같음
CAT_GUIDE_EDU = ("동물사랑배움터 '반려묘 입양 전 교육': 누구나 회원가입 후 온라인으로 들을 수 있는 입양 예정자 교육 "
                 "(출처 동물사랑배움터)")


def guide_evidence(prefix: str = "", aspect: Aspect | None = None, profile: Iterable[str] = (), *,
                   edu: bool = False, cat: bool = False) -> dict[str, Item]:
    """보호소에 물어볼 질문(물은 것에 맞는 두 개). edu: 입양 전 교육 안내도(처음 키운다고 했거나 보호소 질문을 물었을 때)."""
    text = "보호소에 물어보면 좋은 질문(Re:봄 안내): " + " / ".join(guide_questions(aspect, profile, cat))
    out: dict[str, Item] = {f"{prefix}breedinfo.guide_questions": (text, "품종 자료", None, None, None)}
    if edu:
        out[f"{prefix}breedinfo.guide_edu"] = ((CAT_GUIDE_EDU, "품종 자료", "동물사랑배움터", CAT_EDU_URL, None) if cat
                                               else (GUIDE_EDU, "품종 자료", "동물사랑배움터", EDU_URL, None))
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

