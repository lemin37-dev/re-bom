"""챗봇 품종 정보 표 만들기 → src/rebom/serving/chat/data/breed_info.json

챗봇이 "말티즈는 어떤 성격이야?" 같은 품종 질문에 쓰는 대표 정보. 칸마다 출처를 적고, 자료가 없는 칸은 비운다
(챗봇은 빈 칸을 '공개 자료에 없어 알 수 없음'으로 답한다. 지어내지 않는다).

- 품종: 강아지 62종(tagging/data/breed_candidates_3y.json, 품종 필터·사진 품종 후보와 같은 목록).
- 출처 (AKC·The Dog API 는 쓰지 않음. The Dog API 는 2026-09-20 데이터 라이선스 조건으로 저장·공개·AI 전달이 막혀 12-08 뺐다):
  1. FCI 품종 목록 — GitHub paiv/fci-breeds CSV(MIT, 원 출처 fci.be). 원산국·FCI 그룹·분류·표준 링크.
  2. 국립축산과학원 축종별 품종해설 정보(개) — 공공데이터포털 15147272, 공공누리 제1유형(출처표시).
     https://apis.data.go.kr/1390906/newDogVariInfo/list2 (76종). 해설 글의 원산지·역사와 용도·성격·외모·모색ㆍ모질·
     사육 요점과 국내 품종의 체중·체고·털색. 62종 중 36종이 대응된다.
  3. 국가유산청 국가유산 검색 공개 API — 진도개·삽살개·동경이 천연기념물 지정과 설명 원문에서 뽑은 사실.
  4. Re:봄 보호 공고 — 품종별 성견(1살 이상, 믹스 제외) 공고 몸무게 10~90% 범위. 품종 대표값이 아니라 보호소 실측 기록.
  5. Wikidata (CC0) — 몸무게(P2067)·키(P2048)·기대 수명(P2250). 국립축산과학원 체중·체고가 없는 품종의 대표 몸무게·키와
     수명. 암수(P21)·최소/최대(P518) 한정어를 읽어 '암컷 a~bkg, 수컷 c~dkg' 꼴로 쓰고, 인치·파운드는 cm·kg 로 바꾼다.
     범위 없이 값이 하나뿐이면 '약 a (범위 없이 한 값)'으로 밝힌다.
     Wikidata 는 누구나 고치는 자료라 진술마다 붙은 참고 출처를 본다: FCI 품종 표준(fci.be)·영국 켄넬클럽이 출처인
     진술만 쓰고, 출처 없음·AKC(이 프로젝트에서 쓰지 않음)·개인 블로그·애견 쇼핑몰 출처는 버린다(12-08 평가).
- 영문 값(원산지·FCI 그룹·분류)은 아래 번역표로 '한국어(영어 원문)'으로 바꿔 넣는다. 품종 표준 이름(FCI 65 MALTESE)은 그대로.

사용:
  # 1) 국립축산과학원 응답 받기(키는 .env 의 DATA_API, 출력 파일에 키가 남지 않는다)
  python scripts/chat/build_breed_info.py --fetch-nias nias_dog_breeds.json
  # 2) 보호 공고 몸무게(선택): {공고 품종명: {n, p10, p50, p90}} JSON (RDS service_notice 에서 뽑음)
  # 3) Wikidata(키 필요 없음)
  python scripts/chat/build_breed_info.py --fetch-wikidata wikidata_dog_breeds.json
  python scripts/chat/build_breed_info.py --nias nias_dog_breeds.json --fci fci-breeds.csv \
      --notice-weights notice_weights.json --wikidata wikidata_dog_breeds.json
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

NIAS = "국립축산과학원"
NIAS_URL = "https://www.data.go.kr/data/15147272/openapi.do"
NIAS_API = "https://apis.data.go.kr/1390906/newDogVariInfo/list2"
NOTICES = "Re:봄 보호 공고"
FCI = "FCI"
HERITAGE = "국가유산청"
HERITAGE_URL = "https://www.heritage.go.kr"
WIKIDATA = "Wikidata"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"

# 품종 → Wikidata 항목. 진도견·포메라니안·삽살개·풍산견·동경견·마리노이즈·테르뷰렌·세인트 버나드는 값 있는 항목이 없다.
# 푸들·미텔 스피츠는 Wikidata 값이 여러 크기를 합친 것이라 넣지 않는다.
WIKIDATA_QID: dict[str, str] = {
    "말티즈": "Q38751",  # Maltese
    "비숑 프리제": "Q37600",  # Bichon Frisé
    "라브라도 리트리버": "Q38726",  # Labrador Retriever
    "시바": "Q39315",  # Shiba Inu
    "치와와": "Q653",  # Chihuahua
    "스피츠": "Q38126",  # Japanese Spitz
    "프렌치 불독": "Q29149",  # French Bulldog
    "보더 콜리": "Q37710",  # border collie
    "골든 리트리버": "Q38686",  # Golden Retriever
    "시베리안 허스키": "Q39295",  # Siberian Husky
    "웰시 코기 펨브로크": "Q38783",  # Pembroke Welsh Corgi
    "시츄": "Q39357",  # Shih Tzu
    "요크셔 테리어": "Q39330",  # Yorkshire Terrier
    "미니어쳐 핀셔": "Q38990",  # Miniature Pinscher
    "라이카": "Q39435",  # West Siberian Laika
    "닥스훈트": "Q29099",  # dachshund
    "사모예드": "Q39002",  # Samoyed
    "웰시 코기 카디건": "Q29072",  # Cardigan Welsh Corgi
    "슈나우져": "Q38999",  # Miniature Schnauzer
    "노퍽 테리어": "Q38940",  # Norfolk Terrier
    "포인터": "Q769804",  # English Pointer
    "셰퍼드": "Q38280",  # German Shepherd
    "이탈리안 그레이 하운드": "Q38503",  # Italian Greyhound
    "브리타니 스파니엘": "Q38156",  # Brittany
    "베들링턴 테리어": "Q37582",  # Bedlington Terrier
    "비글": "Q21102",  # beagle
    "잭 러셀 테리어": "Q38287",  # Jack Russell Terrier
    "차우차우": "Q29013",  # Chow Chow
    "말라뮤트": "Q21206",  # Alaskan Malamute
    "코카 스파니엘": "Q38533",  # English Cocker Spaniel
    "빠삐용(콘티넨탈 토이 스파니엘)": "Q38115",  # Papillon
    "샤페이": "Q38972",  # Shar Pei
    "노리치 테리어": "Q38934",  # Norwich Terrier
    "보스턴 테리어": "Q37550",  # Boston Terrier
    "휘펫": "Q39122",  # Whippet
    "그레이트 피레니즈": "Q37803",  # Pyrenean Mountain Dog
    "아메리칸 코카 스파니엘": "Q38063",  # American Cocker Spaniel
    "핏불테리어": "Q37612",  # American Pit Bull Terrier
    "페키니즈": "Q38959",  # Pekingese
    "그레이 하운드": "Q38571",  # greyhound
    "오스트레일리안 켈피": "Q37520",  # Australian Kelpie
    "저먼 쇼트헤어드 포인터": "Q38084",  # German Shorthaired Pointer
    "도베르만": "Q38358",  # Dobermann
    "그레이트 덴": "Q5414",  # Great Dane
    "퍼그": "Q38698",  # pug
    "비즐라": "Q38819",  # Vizsla
    "불독": "Q38383",  # Bulldog
    "코카시안 오브차카(코카시안 셰퍼드 독)": "Q38576",  # Caucasian Shepherd Dog
    "도사": "Q38991",  # Tosa
    "실키테리어": "Q37524",  # Australian Silky Terrier
    "달마시안": "Q17504",  # Dalmatian
    "아메리칸불리": "Q5570",  # American Bully
}

# 62종 → (국립축산과학원 품종 번호 spciesSn, FCI 번호들). 국립축산과학원 76종에 없는 품종은 None.
# FCI 에 없는 품종: 삽살개·풍산견·동경견(국내 품종), 핏불테리어·아메리칸불리(FCI 미공인).
# 코카 스파니엘은 잉글리시(FCI 5)로 둔다. 아메리칸 코카 스파니엘은 따로 있다.
# 국립축산과학원 자료는 품종 하나에 한 줄이다. 슈나우저(자이언트만 있음)·이탈리안 그레이하운드(그레이하운드와 다름)처럼
# 같은 품종이 아닌 것은 대응하지 않는다.
MAP: dict[str, tuple[int | None, tuple[int, ...]]] = {
    "푸들": (73, (172,)),
    "진도견": (59, (334,)),
    "말티즈": (16, (65,)),
    "포메라니안": (71, (97,)),
    "비숑 프리제": (None, (215,)),
    "라브라도 리트리버": (12, (122,)),
    "시바": (None, (257,)),
    "치와와": (60, (218,)),
    "스피츠": (None, (262,)),
    "프렌치 불독": (74, (101,)),
    "보더 콜리": (21, (297,)),
    "골든 리트리버": (1, (111,)),
    "시베리안 허스키": (None, (270,)),
    "웰시 코기 펨브로크": (51, (39,)),
    "시츄": (37, (208,)),
    "요크셔 테리어": (49, (86,)),
    "미니어쳐 핀셔": (None, (185,)),
    "라이카": (None, (306,)),
    "닥스훈트": (5, (148,)),
    "사모예드": (None, (212,)),
    "삽살개": (30, ()),
    "웰시 코기 카디건": (52, (38,)),
    "슈나우져": (None, (183, 182, 181)),
    "노퍽 테리어": (None, (272,)),
    "포인터": (56, (1,)),
    "셰퍼드": (10, (166,)),
    "이탈리안 그레이 하운드": (None, (200,)),
    "풍산견": (None, ()),
    "브리타니 스파니엘": (None, (95,)),
    "동경견": (11, ()),
    "베들링턴 테리어": (19, (9,)),
    "비글": (27, (161,)),
    "마리노이즈": (None, (15,)),
    "잭 러셀 테리어": (None, (345,)),
    "차우차우": (None, (205,)),
    "말라뮤트": (None, (243,)),
    "코카 스파니엘": (55, (5,)),
    "빠삐용(콘티넨탈 토이 스파니엘)": (68, (77,)),
    "샤페이": (31, (309,)),
    "노리치 테리어": (None, (72,)),
    "보스턴 테리어": (20, (140,)),
    "휘펫": (76, (162,)),
    "그레이트 피레니즈": (8, (137,)),
    "아메리칸 코카 스파니엘": (41, (167,)),
    "핏불테리어": (None, ()),
    "페키니즈": (70, (207,)),
    "그레이 하운드": (2, (158,)),
    "오스트레일리안 켈피": (None, (293,)),
    "저먼 쇼트헤어드 포인터": (None, (119,)),
    "도베르만": (9, (143,)),
    "그레이트 덴": (7, (235,)),
    "벨지안 셰퍼드 독(테르뷰렌)": (None, (15,)),
    "퍼그": (69, (253,)),
    "비즐라": (None, (57,)),
    "불독": (26, (149,)),
    "미텔 스피츠": (None, (97,)),
    "세인트 버나드": (32, (61,)),
    "코카시안 오브차카(코카시안 셰퍼드 독)": (None, (328,)),
    "도사": (66, (260,)),
    "실키테리어": (None, (236,)),
    "달마시안": (6, (153,)),
    "아메리칸불리": (None, ()),
}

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


def field(value: str | None, source: str, url: str | None = None) -> dict | None:
    value = " ".join(str(value).split()) if value else ""
    return {"value": value, "source": source, "url": url} if value else None


# 국립축산과학원 해설 글의 소제목 → 칸. 소제목이 없는 글(국내 품종)은 글 전체를 nias_summary 로 둔다.
NIAS_SECTIONS = {"원산지": "nias_origin", "역사와 용도": "history", "성격": "temperament", "외모": "appearance",
                 "모색ㆍ모질": "coat", "모색·모질": "coat", "사육 요점": "care", "이름의 유래": "name_origin"}
_HEAD = re.compile(r"^\s*(" + "|".join(re.escape(k) for k in NIAS_SECTIONS) + r")\s*[:：]\s*(.*)$")


def nias_sections(text: str) -> dict[str, str]:
    """'원산지 : 프랑스\n성격 : 활동적이며 …' → {nias_origin: 프랑스, temperament: 활동적이며 …}. 소제목 없는 줄은 앞 칸에 잇는다."""
    out: dict[str, str] = {}
    key = None
    for line in (text or "").splitlines():
        m = _HEAD.match(line)
        if m:
            key = NIAS_SECTIONS[m.group(1)]
            out[key] = m.group(2).strip()
        elif key and line.strip():
            out[key] = f"{out[key]} {line.strip()}"
    if not out and (text or "").strip():
        out["nias_summary"] = text.strip()
    return {k: v for k, v in out.items() if v}


def nias_fields(row: dict) -> dict[str, dict]:
    """국립축산과학원 행 하나 → 칸(출처 국립축산과학원). 국내 품종은 체중·체고·털색 칸이 따로 있다."""
    url = NIAS_URL
    out = {k: field(v, NIAS, url) for k, v in nias_sections(row.get("explna", "")).items()}
    out["weight"] = field(row.get("frwg"), NIAS, url)
    out["height"] = field(row.get("wthg"), NIAS, url)
    coat = " / ".join(x for x in (row.get("harColr"), row.get("harStle")) if x)
    if coat and "coat" not in out:
        out["coat"] = field(coat, NIAS, url)
    out["purpose"] = field(row.get("brdPurpsCodeNm"), NIAS, url)
    return {k: v for k, v in out.items() if v}


# 성격 글 → '비슷한 친구들 보기'에서 공고 글을 찾을 기질 단어. 고정 표만 쓴다(모델이 뽑지 않음). 부정('공격적이지 않')과
# 감각을 말하는 '예민'(후각·청각이 예민)은 넣지 않는다.
TEMPERAMENT_WORDS = (
    ("영리", "영리함"), ("지적", "영리함"), ("총명", "영리함"), ("충성", "충성스러움"), ("충직", "충성스러움"),
    ("복종", "말을 잘 들음"), ("말을 잘 듣", "말을 잘 들음"), ("훈련시키기 쉽", "말을 잘 들음"),
    ("교육시키기 쉽", "말을 잘 들음"), ("온순", "순함"), ("온화", "순함"), ("얌전", "얌전함"), ("활발", "활발함"),
    ("활동적", "활발함"), ("명랑", "명랑함"), ("쾌활", "명랑함"), ("애교", "애교가 많음"), ("애정", "애정이 많음"),
    ("사교", "사람을 잘 따름"), ("친근", "사람을 잘 따름"), ("우호", "사람을 잘 따름"), ("호기심", "호기심이 많음"), ("경계", "경계심이 있음"), ("용감", "용감함"),
    ("대담", "용감함"), ("차분", "차분함"), ("침착", "차분함"), ("독립", "독립적임"), ("고집", "고집이 있음"),
    ("장난", "장난기가 많음"),
)


def _negated(text: str, end: int) -> bool:
    """말 뒤 같은 구절(쉼표·마침표 전) 안에 '않'·'없'이 오면 부정. 예: '경계심을 나타내지 않으나', '공격적이지 않고'."""
    tail = re.split(r"[,.]", text[end:end + 15], maxsplit=1)[0]
    return "않" in tail or "없" in tail


def temperament_words(text: str | None) -> list[str]:
    text = text or ""
    found = []
    for stem, word in TEMPERAMENT_WORDS:
        if any(not _negated(text, m.end()) for m in re.finditer(re.escape(stem), text)):
            found.append(word)
    return list(dict.fromkeys(found))


WD_PROPS = {"P2067": "weight", "P2048": "height", "P2250": "life_span"}
# 단위 항목 → (화면 단위, 곱할 수, 원래 단위 이름). 바꾼 단위는 값 끝에 '(원자료 인치)'처럼 밝힌다.
WD_UNITS = {"Q11570": ("kg", 1.0, None), "Q100995": ("kg", 0.45359237, "파운드"), "Q174728": ("cm", 1.0, None),
            "Q218593": ("cm", 2.54, "인치"), "Q11573": ("cm", 100.0, "미터"), "Q577": ("년", 1.0, None)}
WD_MIN, WD_MAX = "Q10585806", "Q10578722"  # P518(적용 부분) 최솟값·최댓값
WD_SEX = {"female organism": "암컷", "male organism": "수컷", "female": "암컷", "male": "수컷"}  # 항목마다 쓰는 성별 항목이 다름


def _num(x: float) -> str:
    """원자료 숫자는 그대로(11.3), 단위를 바꾼 값만 소수 한 자리(5인치 → 12.7)."""
    return f"{round(x, 1):g}"


TRUSTED_REFS = ("fci.be", "thekennelclub.org.uk")  # 참고 출처 주소·이름에 이 말이 있어야 쓴다


def trusted(row: dict) -> bool:
    refs = " ".join(row.get("refs") or ()).lower()
    return any(t in refs for t in TRUSTED_REFS) or "the kennel club" in refs


def wikidata_value(rows: list[dict]) -> str | None:
    """한 품종·한 속성의 진술들 [{amount, unit, sex, part}] → '암컷 15.5~23kg, 수컷 20.5~28kg' 같은 글.
    최소/최대 한정어가 짝이면 범위, 한정어 없는 값이 여럿이면 그 사이 범위, 하나뿐이면 '약 a (범위 없이 한 값)'."""
    groups: dict[str | None, dict[str, list[float]]] = {}
    units, converted = set(), set()
    for r in rows:
        if r["unit"] not in WD_UNITS:
            continue
        unit, mul, orig = WD_UNITS[r["unit"]]
        units.add(unit)
        if orig:
            converted.add(orig)
        kind = {WD_MIN: "min", WD_MAX: "max"}.get(r.get("part") or "", "val")
        groups.setdefault(WD_SEX.get(r.get("sex") or ""), {"min": [], "max": [], "val": []})[kind].append(
            float(r["amount"]) * mul)
    if len(units) != 1:
        return None
    unit = units.pop()
    parts, single = [], False
    for sex in sorted(groups, key=lambda s: ("암컷", "수컷", None).index(s)):
        g = groups[sex]
        lo, hi = min(g["min"] + g["val"], default=None), max(g["max"] + g["val"], default=None)
        if g["min"] and not g["max"] and not g["val"]:
            text = f"최소 {_num(lo)}{unit}"
        elif g["max"] and not g["min"] and not g["val"]:
            text = f"최대 {_num(hi)}{unit}"
        elif lo is not None and hi is not None and _num(lo) != _num(hi):
            text = f"{_num(lo)}~{_num(hi)}{unit}"
        else:
            text, single = f"약 {_num(hi)}{unit}", True
        parts.append(f"{sex} {text}" if sex else text)
    if not parts:
        return None
    # 인치·파운드는 cm·kg 로 바꿔 쓰고 따로 밝히지 않는다(12-08 사용자 결정)
    return ", ".join(parts) + (" (범위 없이 한 값)" if single else "")


def wikidata_fields(name: str, wd: dict[str, list[dict]]) -> dict[str, dict]:
    q = WIKIDATA_QID.get(name)
    if not q or q not in wd:
        return {}
    url = f"https://www.wikidata.org/wiki/{q}"
    out = {}
    for pid, key in WD_PROPS.items():
        rows = [r for r in wd[q] if r["pid"] == pid and trusted(r)]
        out[key] = field(wikidata_value(rows), WIKIDATA, url) if rows else None
    return {k: v for k, v in out.items() if v}


def fetch_wikidata(qids: list[str]) -> dict[str, list[dict]]:
    """Wikidata 항목들 → {QID: [{pid, amount, unit, sex, part}]}. 진술마다 한 줄(한정어 조인으로 생긴 겹침은 지운다)."""
    import urllib.parse
    import urllib.request

    query = """SELECT ?b ?st ?pid ?amt ?unit ?sexL ?part ?ref WHERE {
 VALUES ?b { %s }
 VALUES (?pid ?p ?psv) { ("P2067" p:P2067 psv:P2067) ("P2048" p:P2048 psv:P2048) ("P2250" p:P2250 psv:P2250) }
 ?b ?p ?st . ?st wikibase:rank ?rank FILTER(?rank != wikibase:DeprecatedRank)
 ?st ?psv ?v . ?v wikibase:quantityAmount ?amt ; wikibase:quantityUnit ?unit .
 OPTIONAL { ?st pq:P21 ?sex . ?sex rdfs:label ?sexL FILTER(lang(?sexL)="en") }
 OPTIONAL { ?st pq:P518 ?part }
 OPTIONAL { ?st prov:wasDerivedFrom ?r . { ?r pr:P854 ?ref } UNION { ?r pr:P248 ?s . ?s rdfs:label ?ref FILTER(lang(?ref)="en") } }
}""" % " ".join(f"wd:{q}" for q in qids)
    req = urllib.request.Request(f"{WIKIDATA_SPARQL}?{urllib.parse.urlencode({'query': query})}",
                                 headers={"Accept": "application/sparql-results+json",
                                          "User-Agent": "rebom-breed-info/0.1 (https://github.com/lemin37-dev/re-bom)"})
    rows = json.load(urllib.request.urlopen(req, timeout=60))["results"]["bindings"]
    out: dict[str, dict[str, dict]] = {}
    tail = lambda x: x["value"].rsplit("/", 1)[-1]
    for r in rows:
        d = out.setdefault(tail(r["b"]), {}).setdefault(r["st"]["value"], {
            "pid": r["pid"]["value"], "amount": r["amt"]["value"], "unit": tail(r["unit"]),
            "sex": r.get("sexL", {}).get("value"), "part": tail(r["part"]) if "part" in r else None, "refs": []})
        if "ref" in r and r["ref"]["value"] not in d["refs"]:
            d["refs"] = sorted(d["refs"] + [r["ref"]["value"]])
    return {q: sorted(v.values(), key=lambda d: (d["pid"], d["sex"] or "", d["part"] or "", float(d["amount"])))
            for q, v in sorted(out.items())}


SIZE_EDGES = (10, 25)  # Silver size 와 같은 경계(kg): 10 미만 소형, 25 미만 중형, 그 이상 대형


def size_class(rng: tuple[float, float] | None) -> str | None:
    """몸무게 범위가 한 크기 안에 들 때만 그 크기. 걸치면(예: 7~11kg) None — 크기로 거르지 않는다."""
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


def _squash(name: str) -> str:
    return "".join(name.split()).replace("져", "저").replace("쳐", "처")


def notice_weight(name: str, weights: dict[str, dict], aliases: dict[str, list[str]]) -> dict | None:
    """품종 이름과 그 공고 품종명들 → 보호 공고 몸무게 {n, p10, p50, p90}. 공고 품종명이 여럿이면 건수가 가장 많은 것."""
    keys = {_squash(k): k for k in weights}
    rows = [weights[keys[_squash(a)]] for a in (name, *aliases.get(name, ())) if _squash(a) in keys]
    return max(rows, key=lambda r: r["n"]) if rows else None


def build(nias: list[dict], fci_rows: dict[int, dict], weights: dict[str, dict] | None = None,
          aliases: dict[str, list[str]] | None = None, wikidata: dict[str, list[dict]] | None = None) -> dict:
    by_id = {int(r["spciesSn"]): r for r in nias}
    names = [b["name"] for b in json.loads(CANDIDATES.read_text(encoding="utf-8"))["breeds"]]
    missing = sorted(set(names) - set(MAP))
    if missing:
        raise SystemExit(f"대응표에 없는 품종: {missing}")
    breeds = {}
    for name in names:
        nias_id, fci_ids = MAP[name]
        if nias_id is not None and nias_id not in by_id:
            raise SystemExit(f"{name}: 국립축산과학원 응답에 품종 번호 {nias_id} 가 없음")
        fields: dict[str, dict] = nias_fields(by_id[nias_id]) if nias_id is not None else {}
        nias_origin = fields.pop("nias_origin", None)
        fci = [fci_rows[i] for i in fci_ids]
        if fci:
            f0 = fci[0]
            fields["origin"] = field(ko(ORIGIN_KO, f0["country"], "원산국"), FCI, f0["url"])
            group = ko(FCI_GROUP_KO, f0["group"], "FCI 그룹") + (
                f" — {ko(FCI_SECTION_KO, f0['section'], 'FCI 분류')}" if f0.get("section") else "")
            fields["fci_group"] = field(group, FCI, f0["url"])
            fields["fci_standard"] = field(" / ".join(f"FCI {r['id']} {r['name']}" for r in fci), FCI,
                                           f0.get("pdf") or f0["url"])
        elif nias_origin:
            fields["origin"] = nias_origin
        for key, value in HERITAGE_FACTS.get(name, {}).items():
            fields[key] = field(value, HERITAGE, HERITAGE_URL)
        if name in HERITAGE_FACTS and "origin_ko" in fields:  # 국내 품종은 국가유산청 설명을 원산지로
            fields["origin"] = fields.pop("origin_ko")
        for key, value in wikidata_fields(name, wikidata or {}).items():  # 국립축산과학원 체중·체고가 먼저
            fields.setdefault(key, value)
        w = notice_weight(name, weights or {}, aliases or {})
        if w:
            fields["notice_weight"] = field(
                f"성견 공고 {w['n']}마리 중 10~90%가 {w['p10']:g}~{w['p90']:g}kg (가운데 값 {w['p50']:g}kg)", NOTICES, None)
        rng = (w["p10"], w["p90"]) if w else None
        temper = " ".join(f["value"] for k in ("temperament", "heritage_temperament") if (f := fields.get(k)))
        # similar: '비슷한 친구들 보기'에서 닮은 믹스견이 없을 때 쓰는 크기(보호 공고 몸무게)·기질(해설 글의 고정 단어)
        breeds[name] = {"fields": {k: v for k, v in fields.items() if v},
                        "similar": {"size": size_class(rng), "weight_kg": list(rng) if rng else None,
                                    "temperament": temperament_words(temper),
                                    "source": " · ".join(x for x in (NIAS if temper else None, NOTICES if w else None) if x)
                                    or None}}
    return {
        "built": date.today().isoformat(),
        "sources": {
            FCI: "FCI 품종 목록 (GitHub paiv/fci-breeds, MIT, 원 출처 fci.be)",
            NIAS: "농촌진흥청 국립축산과학원 축종별 품종해설 정보(개), 공공데이터포털 15147272, 공공누리 제1유형(출처표시)",
            HERITAGE: "국가유산청 국가유산 검색 공개 API (천연기념물)",
            NOTICES: "Re:봄 보호 공고(RDS service_notice) 성견·믹스 제외 몸무게 분포",
            WIKIDATA: "Wikidata (CC0) 몸무게 P2067·키 P2048·기대 수명 P2250 중 참고 출처가 FCI 품종 표준·영국 켄넬클럽인 진술만",
        },
        "breeds": breeds,
    }


def fetch_nias(key: str) -> list[dict]:
    """국립축산과학원 품종해설(개) 전체 → 행 목록(XML item 을 dict 로). 키는 결과에 넣지 않는다."""
    import urllib.parse
    import urllib.request
    import xml.etree.ElementTree as ET

    rows: list[dict] = []
    page = 1
    while True:
        q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": 100})
        root = ET.fromstring(urllib.request.urlopen(f"{NIAS_API}?{q}", timeout=30).read())
        if root.findtext(".//resultCode") not in ("00", "200"):
            raise SystemExit(f"국립축산과학원 응답 오류: {root.findtext('.//resultCode')} {root.findtext('.//resultMsg')}")
        items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
        rows += items
        if len(rows) >= int(root.findtext(".//totalCount") or 0) or not items:
            return rows
        page += 1


def main() -> None:
    import os

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fetch-nias", type=Path, help="국립축산과학원 응답을 받아 이 파일에 저장하고 끝낸다 (.env DATA_API)")
    ap.add_argument("--nias", type=Path, help="--fetch-nias 로 받은 JSON")
    ap.add_argument("--fci", type=Path, help="paiv/fci-breeds 의 fci-breeds.csv")
    ap.add_argument("--notice-weights", type=Path, help="{공고 품종명: {n, p10, p50, p90}} (선택)")
    ap.add_argument("--fetch-wikidata", type=Path, help="Wikidata 값을 받아 이 파일에 저장하고 끝낸다 (키 필요 없음)")
    ap.add_argument("--wikidata", type=Path, help="--fetch-wikidata 로 받은 JSON (선택)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    if args.fetch_nias:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
        key = os.environ.get("DATA_API")
        if not key:
            raise SystemExit(".env 에 DATA_API(공공데이터포털 키)가 없음")
        rows = fetch_nias(key)
        args.fetch_nias.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"국립축산과학원 {len(rows)}종 → {args.fetch_nias}")
        return
    if args.fetch_wikidata:
        wd = fetch_wikidata(sorted(set(WIKIDATA_QID.values())))
        args.fetch_wikidata.write_text(json.dumps(wd, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                       newline="\n")
        print(f"Wikidata {len(wd)}항목 → {args.fetch_wikidata}")
        return
    if not (args.nias and args.fci):
        ap.error("--nias 와 --fci 가 필요합니다")
    from rebom.serving import breeds as breed_names

    nias = json.loads(args.nias.read_text(encoding="utf-8"))
    fci_rows = {int(r["id"]): r for r in csv.DictReader(args.fci.open(encoding="utf-8"))}
    weights = json.loads(args.notice_weights.read_text(encoding="utf-8")) if args.notice_weights else None
    aliases = {n: list(breed_names.kind_names((n,))) for n in MAP}
    wikidata = json.loads(args.wikidata.read_text(encoding="utf-8")) if args.wikidata else None
    data = build(nias, fci_rows, weights, aliases, wikidata)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(data['breeds'])}종 → {args.out}")


if __name__ == "__main__":
    main()
