import re


SINGLE_COLORS = {
    "검정": "검정",
    "검정색": "검정",
    "검은색": "검정",
    "흰색": "흰색",
    "하얀색": "흰색",
    "갈색": "갈색",
    "회색": "회색",
    "크림색": "크림색",
}


def parse_color(value):
    # 원본값이 없다면 missing으로 구분한다.
    if value is None or not str(value).strip():
        return None, "missing"

    text = str(value).strip()

    # 명확한 단일 색상만 표준화한다.
    if text in SINGLE_COLORS:
        return SINGLE_COLORS[text], "normalized"

    # 복합 색상이나 모호한 표현은 임의로 해석하지 않는다.
    return None, "needs_review"


_COLOR_ALIASES = {
    "\uac80\uc815\uc0c9": "\uac80\uc815\uacc4\uc5f4",
    "\uac80\uc740\uc0c9": "\uac80\uc815\uacc4\uc5f4",
    "\uac80\uc815": "\uac80\uc815\uacc4\uc5f4",
    "\ud751\uc0c9": "\uac80\uc815\uacc4\uc5f4",
    "\ud558\uc580\uc0c9": "\ud770\uc0c9\uacc4\uc5f4",
    "\ud770\uc0c9": "\ud770\uc0c9\uacc4\uc5f4",
    "\ud770": "\ud770\uc0c9\uacc4\uc5f4",
    "\ud06c\ub9bc": "\ud770\uc0c9\uacc4\uc5f4",
    "\ubbf8\uc0c9": "\ud770\uc0c9\uacc4\uc5f4",
    "\uc544\uc774\ubcf4\ub9ac": "\ud770\uc0c9\uacc4\uc5f4",
    "\ud669\uac08\uc0c9": "\uac08\uc0c9\uacc4\uc5f4",
    "\uace0\ub3d9": "\uac08\uc0c9\uacc4\uc5f4",
    "\ubca0\uc774\uc9c0": "\uac08\uc0c9\uacc4\uc5f4",
    "\uac08\uc0c9": "\uac08\uc0c9\uacc4\uc5f4",
    "\ub178\ub791": "\ub178\ub791\uacc4\uc5f4",
    "\ub178\ub780": "\ub178\ub791\uacc4\uc5f4",
    "\uae08\uc0c9": "\ub178\ub791\uacc4\uc5f4",
    "\uc0b4\uad6c": "\ub178\ub791\uacc4\uc5f4",
    "\uaca8\uc790": "\ub178\ub791\uacc4\uc5f4",
    "\ub808\ubaac": "\ub178\ub791\uacc4\uc5f4",
    "\uce58\uc988": "\ub178\ub791\uacc4\uc5f4",
    "\uc778\uc808\ubbf8": "\ub178\ub791\uacc4\uc5f4",
    "\ud68c\uc0c9": "\ud68c\uc0c9\uacc4\uc5f4",
    "\uc7bf\ube5b": "\ud68c\uc0c9\uacc4\uc5f4",
    "\ud638\ud53c": "\ub178\ub791\uacc4\uc5f4",
    "\ud638\ubc18": "\ub178\ub791\uacc4\uc5f4",
    "\ud638\uad6c": "\ub178\ub791\uacc4\uc5f4",
    "\ube0c\ub9b0\ub4e4": "\ub178\ub791\uacc4\uc5f4",
}

_COLOR_PATTERNS = {
    "\ud638\ud53c": ("\ud638\ud53c", "\ud638\ubc18", "\ud638\uad6c", "\ube0c\ub9b0\ub4e4"),
    "\uc5bc\ub8e9": ("\uc5bc\ub8e9",),
    "\uc0bc\uc0c9": ("\uc0bc\uc0c9",),
    "\ubc18\uc810": ("\ubc18\uc810",),
    "\ud131\uc2dc\ub3c4": ("\ud131\uc2dc\ub3c4",),
    "\uc904\ubb34\ub2ac": ("\uc904\ubb34\ub2ac",),
}


# Common color aliases (v2)
_COLOR_ALIASES.update({
    "블랙": "검정계열",
    "검은": "검정계열",
    "화이트": "흰색계열",
    "백색": "흰색계열",
    "하양": "흰색계열",
    "브라운": "갈색계열",
    "초코": "갈색계열",
    "쵸콜릿": "갈색계열",
    "초콜릿": "갈색계열",
    "실버": "회색계열",
    "그레이": "회색계열",
    "골드": "노랑계열",
    "황색": "노랑계열",
    "누렁": "노랑계열",
})

_SHORT_COLORS = {
    "갈": "갈색계열",
    "검": "검정계열",
    "흑": "검정계열",
    "백": "흰색계열",
    "흰": "흰색계열",
    "회": "회색계열",
    "황": "노랑계열",
    "노": "노랑계열",
}


# Extended aliases based on Silver color EDA.
_COLOR_ALIASES.update({
    "하얀": "흰색계열",
    "연갈": "갈색계열",
    "밤색": "갈색계열",
    "쥐색": "회색계열",
    "재색": "회색계열",
    "우윳빛깔": "흰색계열",
    "햐양": "흰색계열",
    "베잊색": "갈색계열",
    "이이보리": "흰색계열",
    "흑갈색": "갈색계열",
})

_COLOR_PATTERNS["반점"] += ("점박이",)


def _short_color_matches(text):
    vocabulary = dict(_SHORT_COLORS)
    vocabulary.update(_COLOR_ALIASES)
    # Token-only alias: avoid matching 붉은색 or 옅은색.
    vocabulary["은색"] = "회색계열"

    aliases = sorted(vocabulary, key=len, reverse=True)
    result = []

    for match in re.finditer(r"[가-힣]+", text):
        token = match.group()
        pos = 0
        pending = []

        while pos < len(token):
            alias = next(
                (a for a in aliases if token.startswith(a, pos)),
                None,
            )

            if alias is None:
                break

            pending.append(
                (match.start() + pos, vocabulary[alias])
            )
            pos += len(alias)

        # Accept only fully parsed color tokens.
        if pos == len(token):
            result.extend(pending)

    return result


# Preserve the existing yellow-brown classification policy.
_COLOR_ALIASES["황갈"] = "갈색계열"


def _normalize_color_context(text):
    # Accept the typo only in observed color combinations.
    text = re.sub(
        r"([갈황흰백검흑회])([./,+&\s]*)검색(?![가-힣])",
        r"\1\2검정색",
        text,
    )

    # Remove explicitly negated color expressions.
    aliases = sorted(_COLOR_ALIASES, key=len, reverse=True)

    if aliases:
        expression = "|".join(re.escape(a) for a in aliases)
        text = re.sub(
            rf"(?:{expression})\s*(?:아님|아니다|아닌)",
            " ",
            text,
        )

    return text


def parse_color_tags(value, species_name=None):
    if value is None or not str(value).strip():
        return None, None

    text = _normalize_color_context(str(value).strip())
    matches = []
    occupied = set()

    for alias, tag in sorted(
        _COLOR_ALIASES.items(),
        key=lambda pair: len(pair[0]),
        reverse=True,
    ):
        start = 0
        while True:
            pos = text.find(alias, start)
            if pos < 0:
                break
            span = set(range(pos, pos + len(alias)))
            if not occupied.intersection(span):
                matches.append((pos, tag))
                occupied.update(span)
            start = pos + len(alias)

    for pos, tag in _short_color_matches(text):
        if pos not in occupied:
            matches.append((pos, tag))

    tags = list(dict.fromkeys(tag for _, tag in sorted(matches)))
    patterns = [
        (text.find(alias), pattern)
        for pattern, aliases in _COLOR_PATTERNS.items()
        for alias in aliases
        if alias in text
    ]
    pattern = min(patterns)[1] if patterns else None

    species = str(species_name or "").strip().strip("[]")

    if species == "고양이" and pattern is None:
        if "고등어" in text or "태비" in text or "테비" in text:
            pattern = "줄무늬"

    if species == "\uace0\uc591\uc774" and "\uc0bc\uc0c9" in text:
        for tag in (
            "\ud770\uc0c9\uacc4\uc5f4",
            "\uac80\uc815\uacc4\uc5f4",
            "\ub178\ub791\uacc4\uc5f4",
        ):
            if tag not in tags:
                tags.append(tag)

    return tags or ["\uae30\ud0c0"], pattern
