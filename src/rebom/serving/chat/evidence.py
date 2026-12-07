"""근거 모으기 (지시서 5절). 코드만, LLM 없음.

근거는 지금 RDS 에 있는 공고 칸과 태그 행, 그리고 품종 질문(의도 breed)일 때만 품종 자료(breed_info.py, FCI·
The Dog API·국가유산청, 출처 칸 포함)다. 글 카드(card_text)·모델 지식은 넣지 않는다(11절 Q1).
공고 칸은 schemas.to_detail 이 만든 AnimalDetail 에서 읽는다. 화면과 같은 허용 목록이라 보호자 실명(careOwnerNm)·
동물등록번호(rfidCd)가 들어올 길이 없고, 나이·크기도 화면과 같은 규칙으로 나온다.
값이 빈 칸은 근거를 만들지 않는다(빈 근거를 인용하지 못하게).
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from rebom.embedding.text_card import PHONE
from rebom.serving import breeds
from rebom.serving.query_rewrite import Conditions
from rebom.serving.repository import TagRow
from rebom.serving.schemas import AnimalDetail
from rebom.tagging import breed_tags, tag_codes

Label = Literal["공고", "AI 판단", "품종 자료", "검색 유사도"]
# 문장 label 은 근거 중 가장 앞선 것: AI 판단 > 품종 자료 > 검색 유사도 > 공고
LABEL_PRIORITY: tuple[Label, ...] = ("AI 판단", "품종 자료", "검색 유사도", "공고")
AI_SOURCES = ("photo", "text")
# AI 판단 근거가 무엇을 보고 나왔는지. 모델이 성격(공고 글에서 뽑음)까지 '사진을 보고'라고 말하던 것을 막는다
BASIS = {"photo": "사진을 보고 AI 가 판단", "text": "공고 글을 보고 AI 가 판단"}


@dataclass(frozen=True)
class Evidence:
    id: str  # notice.sex, a1.notice.sex, tag.ear.drop, a2.breed_like.1, match.region, rank.similarity, breedinfo.weight
    value: str
    label: Label
    source: str | None = None  # 품종 자료의 출처 이름 (FCI·The Dog API·국가유산청). 화면 '출처' 줄에 쓴다
    url: str | None = None


EvidenceSet = dict[str, Evidence]

SEX = {"M": "수컷", "F": "암컷"}
NEUTER = {"Y": "중성화함", "N": "중성화 안 함"}
SIZE = {"small": "소형(10kg 미만)", "medium": "중형(10~25kg)", "large": "대형(25kg 이상)"}
# 조건의 시·도 단어 → 주소 첫 단어가 시작할 수 있는 이름 (예: 충북 → 충청북도, 전북 → 전북특별자치도·전라북도)
SIDO_NAMES = {"충북": ("충북", "충청북"), "충남": ("충남", "충청남"), "전북": ("전북", "전라북"), "전남": ("전남", "전라남"),
              "경북": ("경북", "경상북"), "경남": ("경남", "경상남")}


def mask(text: str | None) -> str | None:
    """원문 안 전화번호는 [번호]. 연락처 근거는 shelter_tel 하나뿐이다."""
    return PHONE.sub("[번호]", text) if text else text


def _ymd(s: str | None) -> str | None:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else s


def notice_values(d: AnimalDetail) -> dict[str, str | None]:
    """근거 ID(notice.<칸>) → 사람이 읽는 값. 순서가 프롬프트 순서다."""
    return {
        "age": d.age_label,
        "weight": f"{d.weight_kg:g}kg" if d.weight_kg is not None else None,
        "size": SIZE.get(d.size or ""),
        "sex": SEX.get(d.sex or ""),
        "neuter": NEUTER.get(d.neutered or ""),
        "color": d.color,
        "breed": d.breed,
        "special_mark": mask(d.special_mark),
        "sociality": mask(d.sociality),
        "health_note": mask(d.health_note),
        "health_check": mask(d.health_check),
        "vaccination": mask(d.vaccination_check),
        "happen_place": d.happen_place,
        "notice_end": _ymd(d.notice_end),
        "shelter_name": d.shelter.name,
        "shelter_tel": d.shelter.tel,
        "shelter_address": d.shelter.addr,
    }


def _put(out: EvidenceSet, eid: str, value: str | None, label: Label) -> None:
    value = " ".join(str(value).split()) if value is not None else ""
    if value:
        out[eid] = Evidence(eid, value, label)


def tag_label(row: TagRow) -> Label:
    return "AI 판단" if row.source in AI_SOURCES else "공고"


def animal_evidence(d: AnimalDetail, rows: Sequence[TagRow], prefix: str = "") -> EvidenceSet:
    """공고 칸 + 태그 + 닮은 품종. prefix 는 여러 마리일 때 카드 번호(a1. …)."""
    out: EvidenceSet = {}
    for key, value in notice_values(d).items():
        _put(out, f"{prefix}notice.{key}", value, "공고")
    likes = sorted((r for r in rows if r.task == breed_tags.TASK or r.code.startswith(tag_codes.BREED_PREFIX)),
                   key=lambda r: (r.rank is None, r.rank or 0))
    for r in rows:
        if r not in likes:
            basis = BASIS.get(r.source)
            _put(out, f"{prefix}tag.{r.code}", f"{r.label} ({basis})" if basis else r.label, tag_label(r))
    for i, r in enumerate(likes, 1):
        rank = r.rank or i
        sim = f" (닮은 정도 {r.similarity}/100)" if r.similarity is not None else ""
        _put(out, f"{prefix}breed_like.{rank}", f"{rank}위 {r.label}{sim} ({BASIS['photo']})", "AI 판단")
    return out


def match_evidence(d: AnimalDetail, rows: Sequence[TagRow], cond: Conditions, prefix: str = "") -> EvidenceSet:
    """지금 조건과 이 공고 값의 일치(B 용). 조건이 있는 항목만. 태그·닮은 품종으로 맞으면 AI 판단."""
    out: EvidenceSet = {}

    def put(key: str, want: str, have: str | None, ok: bool, label: Label = "공고") -> None:
        _put(out, f"{prefix}match.{key}", f"조건 {want} / 이 아이 {have or '정보 없음'}: {'맞음' if ok else '다름'}", label)

    if cond.regions:
        addr = d.shelter.addr or d.org_name or ""
        sido = addr.split()[0] if addr.split() else ""
        put("region", "·".join(cond.regions), addr, any(sido.startswith(SIDO_NAMES.get(r, (r,))) for r in cond.regions))
    if cond.sex:
        put("sex", SEX[cond.sex], SEX.get(d.sex or ""), d.sex == cond.sex)
    if cond.neuter:
        put("neuter", NEUTER[cond.neuter], NEUTER.get(d.neutered or ""), d.neutered == cond.neuter)
    if cond.size:
        put("size", SIZE[cond.size], SIZE.get(d.size or ""), d.size == cond.size)
    if cond.colors:
        have = set(d.color_groups)
        put("color", "·".join(cond.colors), d.color, bool(have & set(cond.colors)))
    if cond.breeds:
        if d.breed in breeds.kind_names(cond.breeds):
            put("breed", "·".join(cond.breeds), d.breed, True)
        else:
            similar = set(breeds.similar_codes(cond.breeds)) if cond.breed_mode == "similar" else set()
            liked = [r.label for r in rows if r.code in similar]
            if liked:
                put("breed", "·".join(cond.breeds), f"{d.breed}, 사진으로 {'·'.join(liked)} 닮음", True, "AI 판단")
            else:
                put("breed", "·".join(cond.breeds), d.breed, False)
    if cond.tags:
        have = {r.code: r for r in rows}
        names = [tag_codes.get(c).label for c in cond.tags]
        hit = [have[c].label for c in cond.tags if c in have]
        put("tags", "·".join(names), "·".join(hit) if hit else None, bool(hit), "AI 판단")
    return out


def rank_evidence(position: int, similarity: float | None, prefix: str = "") -> EvidenceSet:
    sim = f", 유사도 {similarity:.3f}" if similarity is not None else ""
    out: EvidenceSet = {}
    _put(out, f"{prefix}rank.similarity", f"직전 검색 결과 {position}번째{sim}", "검색 유사도")
    return out


def card_prefix(i: int) -> str:
    """카드 번호 접두어. 응답 animals 순서와 같다(1부터)."""
    return f"a{i}."


def merge(sets: Iterable[EvidenceSet]) -> EvidenceSet:
    out: EvidenceSet = {}
    for s in sets:
        out.update(s)
    return out


def lines(ev: EvidenceSet) -> str:
    """프롬프트용 'ID [label]: 값' 줄."""
    return "\n".join(f"{e.id} [{e.label}]: {e.value}" for e in ev.values())


def label_of(ids: Iterable[str], ev: EvidenceSet) -> Label:
    have = {ev[i].label for i in ids if i in ev}
    return next((label for label in LABEL_PRIORITY if label in have), "공고")
