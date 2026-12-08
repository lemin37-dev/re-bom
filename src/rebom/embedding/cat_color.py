"""고양이 털색 말 (C1 카드, 12-06).

고양이는 털색 계열 필터를 쓰지 않고, 카드 글의 '털색' 줄로 문장 검색만 한다.
사람들은 색 이름보다 치즈·고등어·삼색·턱시도처럼 색과 무늬를 묶은 이름으로 부르므로,
원문에 그 이름이 있거나 색 조합이 분명할 때만 이름을 붙이고 색 이름을 괄호에 함께 둔다.
예: '레몬색&흰색' → '치즈(노란색·흰색)', '검은색흰색황토색조합' → '삼색(검정·흰색·황토색)', '기타(검+흰)' → '검정·흰색'.

추측하지 않는 것: 검정·흰색만으로 턱시도라 하지 않고, 회색 줄무늬만으로 고등어라 하지 않는다.

색을 못 읽을 때 (12-08 사용자 결정):
- '기타'·'혼합'·'믹스'·'기타(믹스)'처럼 보호소가 색을 뭉뚱그려 적은 말은 원문 그대로 털색으로 쓴다('기타()' → '기타').
- '허피스감염'처럼 털색 칸에 색이 아닌 말(질병 등)이 들어간 경우는 털색이 없는 것으로 본다. 카드에도, 화면의
  털색 칸·털색 계열 칩에도 내보내지 않는다(shows_color). 성격도 없으면 카드는 빈 글이고 글 벡터를 만들지 않는다.
공고 원문은 403가지(줄임말 '검흰'·'갈흑백' 포함)라 문자열 표 대신 글자 규칙으로 읽는다.
"""
from __future__ import annotations

import re

# 원문에 있으면 그대로 쓰는 이름 (먼저 찾는다). 값 = (이름, 이름에 딸린 색·무늬, 원문 색을 덧붙일지)
NAMES: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    ("삼색", "삼색", (), True),
    ("3색", "삼색", (), True),
    ("카오스", "카오스", ("검정", "갈색"), False),
    ("턱시도", "턱시도", ("검정", "흰색"), False),
    ("젖소", "젖소", ("검정", "흰색"), False),
    ("고등어", "고등어", ("줄무늬",), True),
    ("치즈", "치즈", ("노란색",), True),
)

# 색 글자 → 색 이름. 긴 말부터 맞춘다('검은'의 '은'이 은색이 되지 않게, '황토'·'황갈'이 '황'보다 먼저)
COLOR_WORDS: tuple[tuple[str, str | None], ...] = (
    ("엷은", None), ("옅은", None), ("짙은", None), ("검은", "검정"), ("암흑", "검정"),
    ("황토", "황토색"), ("황갈", "갈색"), ("밤갈", "갈색"), ("흙갈", "갈색"), ("금갈", "갈색"), ("고동", "갈색"),
    ("쵸콜릿", "갈색"), ("초콜릿", "갈색"), ("하양", "흰색"), ("화이트", "흰색"), ("레몬", "노란색"), ("옐로", "노란색"),
    ("주황", "노란색"), ("골드", "노란색"), ("골든", "노란색"), ("실버", "회색"), ("블루", "회색"), ("재색", "회색"),
    ("아이보리", "크림색"), ("베이지", "크림색"), ("크림", "크림색"), ("살구", "크림색"), ("살색", "크림색"),
    ("검", "검정"), ("흑", "검정"), ("흰", "흰색"), ("백", "흰색"), ("노", "노란색"), ("황", "노란색"), ("금", "노란색"),
    ("갈", "갈색"), ("회", "회색"), ("은", "회색"), ("청", "회색"),
)
PATTERN_WORDS: tuple[tuple[str, str], ...] = (
    ("줄무늬", "줄무늬"), ("태비", "줄무늬"), ("테비", "줄무늬"), ("줄", "줄무늬"),
    ("얼룩", "얼룩"), ("점박", "얼룩"), ("바둑이", "얼룩"), ("호피", "호피무늬"),
    ("포인트", "포인트"), ("말단", "포인트"),
)
COLOR_ORDER = (  # 카드에 쓰는 색 순서(같은 털색이 늘 같은 말이 되게)
    "검정", "흰색", "노란색", "황토색", "갈색", "회색", "크림색")


def _scan(text: str, words) -> list[str]:
    """긴 말부터 지우며 찾는다. 찾은 순서대로, 겹치지 않게."""
    found: list[tuple[int, str]] = []
    rest = text
    for word, name in sorted(words, key=lambda w: -len(w[0])):
        for m in re.finditer(re.escape(word), rest):
            if name:
                found.append((m.start(), name))
        rest = rest.replace(word, " " * len(word))
    return list(dict.fromkeys(name for _, name in sorted(found)))


def _strip(raw: str) -> str:
    s = raw.strip()
    m = re.fullmatch(r"기타\s*\((.*)\)", s)
    return (m.group(1) if m else s).strip()


def parts(raw: str | None, pattern: str | None = None) -> tuple[str | None, list[str], list[str]]:
    """원문 → (이름, 색들, 무늬들). 이름이 없으면 None."""
    text = _strip(raw or "")
    name, implied, keep_colors = None, (), True
    for word, label, colors, keep in NAMES:
        if word in text:
            name, implied, keep_colors = label, colors, keep
            text = text.replace(word, " ")
            break
    patterns = _scan(text, PATTERN_WORDS)
    for word, _ in PATTERN_WORDS:
        text = text.replace(word, " ")
    colors = _scan(text, COLOR_WORDS) if keep_colors else []
    extra = _scan(pattern or "", PATTERN_WORDS)  # Silver 무늬 칸(얼룩·줄무늬·호피…). 삼색·턱시도는 이름이 이미 말한다
    patterns = list(dict.fromkeys([*patterns, *extra]))
    head = [c for c in implied if c in COLOR_ORDER]  # 이름에 딸린 색이 앞 (치즈 → 노란색·흰색)
    colors = head + sorted(set(colors) - set(head), key=COLOR_ORDER.index)
    patterns = list(dict.fromkeys([p for p in implied if p not in COLOR_ORDER] + patterns))
    if name is None:
        name = _derived_name(colors)
        if name == "치즈":
            colors = ["노란색", *[c for c in colors if c != "노란색"]]
    if name == "치즈" and "줄무늬" in patterns:
        patterns.remove("줄무늬")  # 치즈는 대부분 줄무늬라 따로 쓰지 않는다
    return name, colors, patterns


def _derived_name(colors: list[str]) -> str | None:
    """원문에 이름이 없을 때 색 조합이 분명한 것만: 노란색(+흰색) = 치즈, 검정+흰색+노란색/황토색 = 삼색."""
    s = set(colors)
    if s and s <= {"노란색", "흰색"} and "노란색" in s:
        return "치즈"
    if len(s) == 3 and {"검정", "흰색"} <= s and s & {"노란색", "황토색"}:
        return "삼색"
    return None


# 색을 뭉뚱그려 적은 말: 색은 아니지만 원문 그대로 털색으로 쓴다 (12-08)
GENERIC = re.compile(r"(기타|혼합|믹스|기타\s*\(\s*(믹스|혼합)?\s*\))")


def generic(raw: str | None) -> str | None:
    """'기타(믹스)'·'기타'·'혼합' → 원문('기타()' 는 '기타'). 그 밖이면 None."""
    s = re.sub(r"\s+", "", raw or "")
    if not GENERIC.fullmatch(s):
        return None
    return "기타" if s == "기타()" else s


def phrase(raw: str | None, pattern: str | None = None) -> str | None:
    """카드 '털색' 줄에 쓸 말. 색도 무늬도 못 읽으면 '기타'·'혼합' 같은 원문, 그것도 아니면 None (그 줄을 뺀다).
    예: '치즈(노란색·흰색)', '고등어(줄무늬)', '검정·흰색 얼룩', '삼색(검정·흰색·황토색)', '기타(믹스)'."""
    return _phrase(raw, pattern) or generic(raw)


def shows_color(raw: str | None, pattern: str | None = None) -> bool:
    """화면에 털색 원문·털색 계열을 보여도 되는지. 비어 있으면 True(보일 것이 없다), 색이 아닌 말이면 False."""
    if not (raw or "").strip():
        return True
    return phrase(raw, pattern) is not None


def _phrase(raw: str | None, pattern: str | None = None) -> str | None:
    name, colors, patterns = parts(raw, pattern)
    if name == "삼색" and not colors:
        colors = ["검정", "흰색", "노란색"]
    if name:
        inner = patterns + colors if name == "고등어" else colors + patterns  # 고등어는 무늬가 이름의 뜻
        return f"{name}({'·'.join(inner)})" if inner else name
    body = "·".join(colors)
    tail = " ".join(patterns)
    return " ".join(x for x in (body, tail) if x) or None
