"""챗봇 품종 정보 표 만들기 → src/rebom/serving/chat/data/breed_info.json

챗봇이 "말티즈는 어떤 성격이야?" 같은 품종 질문에 쓰는 대표 정보. 칸마다 출처를 적고, 자료가 없는 칸은 비운다
(챗봇은 빈 칸을 '공개 자료에 없어 알 수 없음'으로 답한다. 지어내지 않는다).

- 품종: 강아지 62종(tagging/data/breed_candidates_3y.json, 품종 필터·사진 품종 후보와 같은 목록).
- 출처 (docs/breed_size_table_20261123.md 와 같은 자료, AKC 는 쓰지 않음):
  1. FCI 품종 목록 — GitHub paiv/fci-breeds CSV(MIT, 원 출처 fci.be). 원산국·FCI 그룹·분류·표준 링크.
  2. The Dog API — api.thedogapi.com/v1/breeds (키 필요, Secrets Manager rebom/thedogapi). 몸무게·키·수명·
     기질(temperament)·원래 용도(bred_for)·원산지(FCI 에 없을 때). 설명 글(description·history)과 품종 그룹
     (breed_group, 미국애견협회 분류)은 쓰지 않는다.
  3. 국가유산청 국가유산 검색 공개 API — 진도개·삽살개·동경이 천연기념물 지정과 설명 원문에서 뽑은 사실.
- 영문 값(기질·원산지·FCI 그룹·분류)은 아래 번역표로 '한국어(영어 원문)'으로 바꿔 넣는다. 품종 표준 이름(FCI 65 MALTESE)은 그대로.

사용:
  python scripts/chat/build_breed_info.py --dogapi dogapi_breeds.json --fci fci-breeds.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CANDIDATES = ROOT / "src/rebom/tagging/data/breed_candidates_3y.json"
OUT = ROOT / "src/rebom/serving/chat/data/breed_info.json"

DOG_API = "The Dog API"
DOG_API_URL = "https://thedogapi.com"
FCI = "FCI"
HERITAGE = "국가유산청"
HERITAGE_URL = "https://www.heritage.go.kr"

# 62종 → (Dog API 품종 이름들, FCI 번호들). 크기·종류가 여럿인 품종은 줄을 나눈다(푸들·슈나우저).
# FCI 에 없는 품종: 삽살개·풍산견·동경견(국내 품종), 핏불테리어·아메리칸불리(FCI 미공인).
# 코카 스파니엘은 잉글리시(FCI 5)로 둔다. 아메리칸 코카 스파니엘은 따로 있다.
MAP: dict[str, tuple[tuple[str, ...], tuple[int, ...]]] = {
    "푸들": (("Poodle (Toy)", "Poodle (Miniature)", "Poodle"), (172,)),
    "진도견": (("Jindo",), (334,)),
    "말티즈": (("Maltese",), (65,)),
    "포메라니안": (("Pomeranian",), (97,)),
    "비숑 프리제": (("Bichon Frisé",), (215,)),
    "라브라도 리트리버": (("Labrador Retriever",), (122,)),
    "시바": (("Shiba Inu",), (257,)),
    "치와와": (("Chihuahua",), (218,)),
    "스피츠": (("Japanese Spitz",), (262,)),
    "프렌치 불독": (("French Bulldog",), (101,)),
    "보더 콜리": (("Border Collie",), (297,)),
    "골든 리트리버": (("Golden Retriever",), (111,)),
    "시베리안 허스키": (("Siberian Husky",), (270,)),
    "웰시 코기 펨브로크": (("Pembroke Welsh Corgi",), (39,)),
    "시츄": (("Shih Tzu",), (208,)),
    "요크셔 테리어": (("Yorkshire Terrier",), (86,)),
    "미니어쳐 핀셔": (("Miniature Pinscher",), (185,)),
    "라이카": (("West Siberian Laika",), (306,)),
    "닥스훈트": (("Dachshund",), (148,)),
    "사모예드": (("Samoyed",), (212,)),
    "삽살개": (("Sapsali",), ()),
    "웰시 코기 카디건": (("Cardigan Welsh Corgi",), (38,)),
    "슈나우져": (("Miniature Schnauzer", "Standard Schnauzer", "Giant Schnauzer"), (183, 182, 181)),
    "노퍽 테리어": (("Norfolk Terrier",), (272,)),
    "포인터": (("Pointer",), (1,)),
    "셰퍼드": (("German Shepherd",), (166,)),
    "이탈리안 그레이 하운드": (("Italian Greyhound",), (200,)),
    "풍산견": (("Pungsan",), ()),
    "브리타니 스파니엘": (("Brittany",), (95,)),
    "동경견": (("Donggyeongi",), ()),
    "베들링턴 테리어": (("Bedlington Terrier",), (9,)),
    "비글": (("Beagle",), (161,)),
    "마리노이즈": (("Belgian Malinois",), (15,)),
    "잭 러셀 테리어": (("Jack Russell Terrier",), (345,)),
    "차우차우": (("Chow Chow",), (205,)),
    "말라뮤트": (("Alaskan Malamute",), (243,)),
    "코카 스파니엘": (("English Cocker Spaniel",), (5,)),
    "빠삐용(콘티넨탈 토이 스파니엘)": (("Papillon",), (77,)),
    "샤페이": (("Chinese Shar-Pei",), (309,)),
    "노리치 테리어": (("Norwich Terrier",), (72,)),
    "보스턴 테리어": (("Boston Terrier",), (140,)),
    "휘펫": (("Whippet",), (162,)),
    "그레이트 피레니즈": (("Pyrenean Mountain Dog",), (137,)),
    "아메리칸 코카 스파니엘": (("American Cocker Spaniel",), (167,)),
    "핏불테리어": (("American Pit Bull Terrier",), ()),
    "페키니즈": (("Pekingese",), (207,)),
    "그레이 하운드": (("Greyhound",), (158,)),
    "오스트레일리안 켈피": (("Australian Kelpie",), (293,)),
    "저먼 쇼트헤어드 포인터": (("German Shorthaired Pointer",), (119,)),
    "도베르만": (("Doberman Pinscher",), (143,)),
    "그레이트 덴": (("Great Dane",), (235,)),
    "벨지안 셰퍼드 독(테르뷰렌)": (("Belgian Tervuren",), (15,)),
    "퍼그": (("Pug",), (253,)),
    "비즐라": (("Vizsla",), (57,)),
    "불독": (("Bulldog",), (149,)),
    "미텔 스피츠": (("German Spitz",), (97,)),
    "세인트 버나드": (("Saint Bernard",), (61,)),
    "코카시안 오브차카(코카시안 셰퍼드 독)": (("Caucasian Shepherd Dog",), (328,)),
    "도사": (("Tosa",), (260,)),
    "실키테리어": (("Australian Silky Terrier",), (236,)),
    "달마시안": (("Dalmatian",), (153,)),
    "아메리칸불리": (("American Bully",), ()),
}

# 줄을 나눈 품종의 줄 이름 (Dog API 이름 → 화면 이름)
VARIANT = {"Poodle (Toy)": "토이 푸들", "Poodle (Miniature)": "미니어처 푸들", "Poodle": "스탠다드 푸들",
           "Miniature Schnauzer": "미니어처 슈나우저", "Standard Schnauzer": "스탠다드 슈나우저",
           "Giant Schnauzer": "자이언트 슈나우저"}

# 국가유산청 국가유산 검색 공개 API(종목 16 천연기념물) 상세 응답에서 옮긴 사실 (11-06 받음, 11-23 다시 확인).
# 설명 원문을 짧은 사실로만 나눠 둔다. 원문에 없는 말은 넣지 않는다.
HERITAGE_FACTS: dict[str, dict[str, str]] = {
    "진도견": {
        "heritage": "천연기념물 '진도의 진도개' (지정번호 53)",
        "origin_ko": "전라남도 진도군 일대에서 옛날부터 길러 온 우리나라 특산 품종",
        "heritage_height": "수컷 50~55cm, 암컷 45~50cm",
        "heritage_temperament": "대담하고 충직하며 영리함. 후각과 청각이 예민하고, 멀리 갔다가도 살던 곳으로 돌아오는 성질이 뛰어남",
    },
    "삽살개": {
        "heritage": "천연기념물 '경산의 삽살개' (지정번호 368)",
        "origin_ko": "한반도 동남부 지역에 널리 살던 우리나라 토종개",
        "heritage_height": "수컷 51cm, 암컷 49cm",
        "heritage_temperament": "대담하고 용맹하며 주인에게 충성스러움",
        "heritage_coat": "온몸이 긴 털로 덮여 눈이 털에 가려 보이지 않음",
    },
    "동경견": {
        "heritage": "천연기념물 '경주개 동경이' (지정번호 540)",
        "origin_ko": "경주 지역에서 길러 온 한국 토종개",
        "heritage_coat": "꼬리가 짧거나 없는 것(단미·무미)이 특징",
    },
}


# 영문 값은 '한국어(영어 원문)'으로 바꿔 넣는다. 모델이 그때그때 옮기면 번역이 흔들리므로 고정 표를 쓴다.
# 표에 없는 말이 나오면 만들기를 멈춘다(영어만 나가지 않게). 자료를 새로 받으면 표를 먼저 채운다.
TEMPERAMENT_KO = {
    "adaptable": "적응력이 좋음", "affectionate": "애정이 많음", "alert": "주의 깊음", "aloof": "낯을 가림",
    "athletic": "운동 능력이 좋음", "calm": "차분함", "charming": "매력적임", "confident": "자신감 있음",
    "courageous": "용감함", "curious": "호기심이 많음", "devoted": "헌신적임", "docile": "순종적임",
    "eager to please": "사람을 기쁘게 하려 함", "energetic": "활력이 넘침", "even-tempered": "성격 기복이 적음",
    "fearless": "겁이 없음", "friendly": "친근함", "gentle": "온화함", "happy": "명랑함", "independent": "독립적임",
    "intelligent": "영리함", "lively": "활발함", "loyal": "충성스러움", "merry": "쾌활함", "outgoing": "사교적임",
    "patient": "참을성이 있음", "playful": "장난기가 많음", "protective": "보호 본능이 강함", "smart": "똑똑함",
    "work-focused": "일에 집중함",
}
ORIGIN_KO = {
    "AUSTRALIA": "호주", "BELGIUM": "벨기에", "BELGIUM, FRANCE": "벨기에·프랑스",
    "CENTRAL MEDITERRANEAN BASIN": "지중해 중부", "CHINA": "중국", "CROATIA": "크로아티아", "FRANCE": "프랑스",
    "GERMANY": "독일", "GREAT BRITAIN": "영국", "HUNGARY": "헝가리", "ITALY": "이탈리아", "JAPAN": "일본",
    "MEXICO": "멕시코", "NORTHERN RUSSIA, SIBERIA": "러시아 북부·시베리아", "RUSSIAN FEDERATION": "러시아",
    "SWITZERLAND": "스위스", "Tibet (China)": "티베트(중국)", "UNITED STATES OF AMERICA": "미국",
    "United States": "미국", "KOREA (REPUBLIC OF)": "대한민국", "Korea": "한국", "Gyeongju, South Korea": "대한민국 경주",
    "Pungsan County, North Korea (Kaema Plateau region)": "북한 풍산군, 개마고원 일대",
}
# FCI 그룹(번호는 FCI 품종 분류의 그룹 번호)과 분류(section)
FCI_GROUP_KO = {
    "Sheepdogs and Cattledogs": "1그룹 목양견·목축견", "Pinscher and Schnauzer": "2그룹 핀셔·슈나우저",
    "Terriers": "3그룹 테리어", "Dachshunds": "4그룹 닥스훈트", "Spitz and primitive types": "5그룹 스피츠·원시견",
    "Scent hounds and related breeds": "6그룹 후각 하운드", "Pointing Dogs": "7그룹 포인팅 독",
    "Retrievers": "8그룹 리트리버·플러싱·워터독", "Companion and Toy Dogs": "9그룹 반려견·토이견",
    "Sighthounds": "10그룹 시각 하운드",
}
FCI_SECTION_KO = {
    "Bichons and related breeds": "비숑 계열", "Chihuahueno": "치와와", "Continental Toy Spaniel and others": "콘티넨탈 토이 스패니얼 등",
    "Japan Chin and Pekingese": "재패니즈 친·페키니즈", "Poodle": "푸들", "Small Molossian type Dogs": "소형 몰로서 타입",
    "Tibetan breeds": "티베트 품종", "Molossian type": "몰로서 타입", "Pinscher and Schnauzer type": "핀셔·슈나우저 타입",
    "British and Irish Pointers and Setters": "영국·아일랜드 포인터·세터", "Continental Pointing Dogs": "대륙 포인팅 독",
    "Flushing Dogs": "플러싱 독", "Retrievers": "리트리버", "Related breeds": "관련 품종", "Scent hounds": "후각 하운드",
    "Cattledogs (except Swiss Cattledogs)": "목축견(스위스 목축견 제외)", "Sheepdogs": "목양견",
    "Short-haired Sighthounds": "단모 시각 하운드", "Asian Spitz and related breeds": "아시아 스피츠 계열",
    "European Spitz": "유럽 스피츠", "Nordic Hunting Dogs": "북방 사냥개", "Nordic Sledge Dogs": "북방 썰매개",
    "Large and medium sized Terriers": "대·중형 테리어", "Small sized Terriers": "소형 테리어", "Toy Terriers": "토이 테리어",
}


def ko(table: dict[str, str], en: str, what: str) -> str:
    """'한국어(영어 원문)'. 표에 없으면 멈춘다."""
    en = " ".join(en.split())
    if en not in table:
        raise SystemExit(f"{what} 번역표에 없음: {en!r} — scripts/chat/build_breed_info.py 표를 채우세요")
    return f"{table[en]}({en})"


def ko_temperament(text: str | None) -> str | None:
    words = [w.strip() for w in (text or "").split(",") if w.strip()]
    return ", ".join(f"{TEMPERAMENT_KO[w.lower()]}({w[:1].upper() + w[1:]})" if w.lower() in TEMPERAMENT_KO
                     else ko(TEMPERAMENT_KO, w.lower(), "기질") for w in words) or None


def field(value: str | None, source: str, url: str | None = None) -> dict | None:
    value = " ".join(str(value).split()) if value else ""
    return {"value": value, "source": source, "url": url} if value else None


def dog_api_lines(rows: list[dict], name: str) -> dict[str, dict]:
    """Dog API 행들 → 칸. 줄이 여럿이면 '토이 푸들 1.8-2.7 / …' 처럼 줄 이름을 붙여 잇는다."""
    multi = len(rows) > 1

    def join(get) -> str | None:
        parts = []
        for r in rows:
            v = get(r)
            if v:
                parts.append(f"{VARIANT.get(r['name'], r['name'])} {v}" if multi else v)
        return " / ".join(parts) or None

    def metric(key: str, unit: str):
        def get(r: dict) -> str | None:
            v = str((r.get(key) or {}).get("metric") or "").strip()
            if not v or v == "NaN":
                return None
            # 'Male: 18-23; Female: 14-19' → '수컷 18-23kg, 암컷 14-19kg'
            parts = [p.strip() for p in v.split(";") if p.strip()]
            return ", ".join(p.replace("Male:", "수컷").replace("Female:", "암컷").strip() + unit for p in parts)
        return get

    url = DOG_API_URL
    out = {
        "weight": field(join(metric("weight", "kg")), DOG_API, url),
        "height": field(join(metric("height", "cm")), DOG_API, url),
        "life_span": field(join(lambda r: r.get("life_span") and f"{r['life_span']}".replace(" years", "") + "년"),
                           DOG_API, url),
        "temperament": field(ko_temperament(rows[0].get("temperament")), DOG_API, url),
        # 62종에는 bred_for 가 없다(Dog API 가 비움). 값이 생기면 번역표가 없으므로 멈춘다
        "bred_for": field(ko({}, rows[0]["bred_for"], "원래 용도") if rows[0].get("bred_for") else None, DOG_API, url),
        "origin_dogapi": field(rows[0].get("origin"), DOG_API, url),  # FCI 원산국이 없을 때만 쓴다(아래에서 번역)
    }
    return {k: v for k, v in out.items() if v}


SIZE_EDGES = (10, 25)  # Silver size 와 같은 경계(kg): 10 미만 소형, 25 미만 중형, 그 이상 대형


def weight_range(rows: list[dict]) -> tuple[float, float] | None:
    """Dog API 몸무게(줄·성별 모두) → (가장 작은 값, 가장 큰 값) kg."""
    nums = [float(x) for r in rows for x in re.findall(r"\d+(?:\.\d+)?", str((r.get("weight") or {}).get("metric") or ""))]
    return (min(nums), max(nums)) if nums else None


def size_class(rng: tuple[float, float] | None) -> str | None:
    """대표 몸무게 범위가 한 크기 안에 들 때만 그 크기. 걸치면(예: 시바 7~11kg) None — 크기로 거르지 않는다."""
    if not rng:
        return None
    lo, hi = rng
    small, medium = SIZE_EDGES
    if hi < small:
        return "small"
    if lo >= small and hi < medium:
        return "medium"
    if lo >= medium:
        return "large"
    return None


def build(dogapi: list[dict], fci_rows: dict[int, dict]) -> dict:
    by_name = {b["name"]: b for b in dogapi}
    names = [b["name"] for b in json.loads(CANDIDATES.read_text(encoding="utf-8"))["breeds"]]
    missing = sorted(set(names) - set(MAP))
    if missing:
        raise SystemExit(f"대응표에 없는 품종: {missing}")
    breeds = {}
    for name in names:
        api_names, fci_ids = MAP[name]
        rows = [by_name[n] for n in api_names if n in by_name]
        if len(rows) != len(api_names):
            raise SystemExit(f"{name}: Dog API 에 없는 이름 {[n for n in api_names if n not in by_name]}")
        fields: dict[str, dict] = dog_api_lines(rows, name)
        fci = [fci_rows[i] for i in fci_ids]
        if fci:
            f0 = fci[0]
            fields["origin"] = field(ko(ORIGIN_KO, f0["country"], "원산국"), FCI, f0["url"])
            group = ko(FCI_GROUP_KO, f0["group"], "FCI 그룹") + (
                f" — {ko(FCI_SECTION_KO, f0['section'], 'FCI 분류')}" if f0.get("section") else "")
            fields["fci_group"] = field(group, FCI, f0["url"])
            fields["fci_standard"] = field(" / ".join(f"FCI {r['id']} {r['name']}" for r in fci), FCI,
                                           f0.get("pdf") or f0["url"])
            if fields.get("origin_dogapi"):
                del fields["origin_dogapi"]
        elif fields.get("origin_dogapi"):
            fields["origin"] = fields.pop("origin_dogapi")
            fields["origin"]["value"] = ko(ORIGIN_KO, fields["origin"]["value"], "원산지")
        for key, value in HERITAGE_FACTS.get(name, {}).items():
            fields[key] = field(value, HERITAGE, HERITAGE_URL)
        if name in HERITAGE_FACTS and "origin_ko" in fields:  # 국내 품종은 국가유산청 설명을 원산지로
            fields["origin"] = fields.pop("origin_ko")
        rng = weight_range(rows)
        words = [TEMPERAMENT_KO[w.strip().lower()] for w in (rows[0].get("temperament") or "").split(",")
                 if w.strip().lower() in TEMPERAMENT_KO]
        # similar: '비슷한 친구들 보기'에서 닮은 믹스견이 없을 때 쓰는 대표 크기·기질 (Dog API 몸무게·기질에서 계산)
        breeds[name] = {"fields": {k: v for k, v in fields.items() if v},
                        "similar": {"size": size_class(rng), "weight_kg": list(rng) if rng else None,
                                    "temperament": words, "source": DOG_API}}
    return {
        "built": date.today().isoformat(),
        "sources": {
            FCI: "FCI 품종 목록 (GitHub paiv/fci-breeds, MIT, 원 출처 fci.be)",
            DOG_API: "The Dog API /v1/breeds (api.thedogapi.com)",
            HERITAGE: "국가유산청 국가유산 검색 공개 API (천연기념물)",
        },
        "breeds": breeds,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dogapi", type=Path, required=True, help="The Dog API /v1/breeds 응답 JSON")
    ap.add_argument("--fci", type=Path, required=True, help="paiv/fci-breeds 의 fci-breeds.csv")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    dogapi = json.loads(args.dogapi.read_text(encoding="utf-8"))
    fci_rows = {int(r["id"]): r for r in csv.DictReader(args.fci.open(encoding="utf-8"))}
    data = build(dogapi, fci_rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(data['breeds'])}종 → {args.out}")


if __name__ == "__main__":
    main()
