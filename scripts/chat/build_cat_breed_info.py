"""챗봇 고양이 품종 정보 표 만들기 → src/rebom/serving/chat/data/cat_breed_info.json

강아지 표(build_breed_info.py)와 같은 꼴로, 고양이 품종 질문("페르시안은 어떤 고양이야?")에 쓰는 대표 정보다.
칸마다 출처와 링크를 적고, 자료가 없는 칸은 비운다(챗봇은 '공개 자료에 없어 알 수 없음'으로 답한다).

- 품종: 보호중 고양이 공고의 품종 원문(2026-12-08 RDS) 중 품종 이름인 것 14종. 공고 이름 변형은 ALIASES.
- 한국 고양이·믹스묘·품종 미기재는 품종 자료가 아니라 안내 문구(POLICY, 12-08 사용자 확정)로 답한다.
- 출처 (The Cat API 는 데이터 라이선스 조건(2026-09-20)으로 쓰지 않는다. 고양이용 공공 품종해설은 찾지 못함):
  1. Wikidata (CC0) — 원산지(P495).
  2. FIFe(국제고양이연맹) 공식 품종 목록 https://fifeweb.org/cats/breeds/ — 인정 여부·카테고리, 품종 소개 페이지·PDF 의
     성격·털 설명을 우리 말로 짧게 요약(문장을 옮기지 않음). 12-08 읽음.
  3. CFA(미국 고양이애호가협회) 품종 페이지 https://cfa.org/breed/<이름>/ — 성격·털 손질·몸무게(파운드 → kg)를 우리 말로
     짧게 요약. 12-08 읽음. 먼치킨은 페이지 없음(404). TICA 는 자동 접속이 막혀(403) 쓰지 않았다.
  4. OMIA(Online Mendelian Inheritance in Animals, 시드니대) — 그 품종 이름이 적힌 유전 질환 중 원인 변이가 알려져 있고
     병원성(P·LP/P)으로 분류된 것만. 변이 분류가 VUS·'평가 전'인 것과 원인 유전자 없는 묶음 항목(비대성 심근병증 일반)은
     넣지 않는다. OMIA 는 라이선스를 따로 밝히지 않고 자유 이용·인용을 요청한다 → 출처 이름과 항목 링크를 단다.
- 수명은 믿을 만한 공개 자료를 찾지 못해 비운다(개와 같은 기준).

사용:
  python scripts/chat/build_cat_breed_info.py
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "src/rebom/serving/chat/data/cat_breed_info.json"

WIKIDATA, FIFE, CFA, OMIA = "Wikidata", "FIFe", "CFA", "OMIA"
FIFE_LIST = "https://fifeweb.org/cats/breeds/"
CFA_LIST = "https://cfa.org/breeds/"
LB = 0.45359237


def wd(q: str) -> str:
    return f"https://www.wikidata.org/wiki/{q}"


def cfa(slug: str) -> str:
    return f"https://cfa.org/breed/{slug}/"


def kg(lb: float) -> str:
    return f"{lb * LB:.1f}kg"


def omia(oid: str) -> str:
    return f"https://omia.org/OMIA{oid}/9685/"


# OMIA 유전 질환 (OMIA 번호 → 한국어 이름). 원인 변이 분류 P·LP/P 인 것만 쓴다.
DISEASE = {
    "000807": "다낭성 신장병(PKD1)",
    "001222": "레버 선천성 흑암시(망막 질환, AIPL1)",
    "000319": "골연골이형성증(접힌 귀와 함께 오는 연골 이상, TRPV4)",
    "002952": "비대성 심근병증(MYBPC3, 열성)",
    "002951": "비대성 심근병증(MYBPC3, 우성)",
    "001244": "망막 변성(rdAc, CEP290)",
    "000844": "적혈구 피루브산 키나아제 결핍증(PKLR)",
    "000881": "망막 위축(간상·원추세포 이형성, CRX)",
    "002389": "척수성 근위축증(LIX1)",
    "002165": "엘러스-단로스 증후군(COL5A1)",
    "000420": "당원병 4형(GBE1)",
}

# 품종 → 칸. 값은 (글, 출처, 링크). 성격·털·손질 글은 출처 페이지를 읽고 우리 말로 요약한 것.
CATS: dict[str, dict] = {
    "페르시안": {
        "origin": ("이란", WIKIDATA, wd("Q42610")),
        "fife": ("인정 품종(카테고리 1, 1949년 창립 때부터)", FIFE, "https://fifeweb.org/cats/breeds/persian/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("persian")),
        "temperament": ("다정하고 조용하며 순한 편으로 소개됨", CFA, cfa("persian")),
        "build": ("중형~대형", CFA, cfa("persian")),
        "coat": ("길고 촘촘하며 부드러운 장모", FIFE, "https://fifeweb.org/cats/breeds/persian/"),
        "care": ("털이 길고 촘촘해 꾸준한 빗질에 시간을 많이 들여야 함", CFA, cfa("persian")),
        "genetic": ("000807", "001222"),
    },
    "터키시 앙고라": {
        "origin": ("튀르키예", WIKIDATA, wd("Q42720")),
        "fife": ("인정 품종(카테고리 2, 1988년부터)", FIFE, "https://fifeweb.org/cats/breeds/turkish-angora/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("turkish-angora")),
        "temperament": ("장난기가 많고 영리하며 활동적인 편으로 소개됨", FIFE,
                        "https://fifeweb.org/cats/breeds/turkish-angora/"),
        "coat": ("속털 없는 중간 길이의 홑털", FIFE, "https://fifeweb.org/cats/breeds/turkish-angora/"),
        "care": ("한 달에 두세 번 빗어 주면 됨", CFA, cfa("turkish-angora")),
    },
    "브리티시 쇼트헤어": {
        "origin": ("영국", WIKIDATA, wd("Q29273")),
        "fife": ("인정 품종(카테고리 3)", FIFE, "https://fifeweb.org/cats/breeds/british-longhair-shorthair/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("british-shorthair")),
        "temperament": ("차분하고 다정하며 느긋한 편이고, 아이·다른 동물과도 잘 지내는 편으로 소개됨", FIFE,
                        "https://fifeweb.org/cats/breeds/british-longhair-shorthair/"),
        "weight": (f"수컷은 {kg(17)}(17파운드)까지 크기도 하고 암컷은 그보다 작음", CFA, cfa("british-shorthair")),
        "coat": ("짧고 아주 빽빽한 털", CFA, cfa("british-shorthair")),
        "care": ("일주일에 한 번 정도 빗어 주면 됨", CFA, cfa("british-shorthair")),
    },
    "브리티시 롱헤어": {
        "origin": ("영국", WIKIDATA, wd("Q29268")),
        "fife": ("인정 품종(카테고리 3, 2017년부터)", FIFE, "https://fifeweb.org/cats/breeds/british-longhair-shorthair/"),
        "cfa": ("CFA 품종 목록에 없음", CFA, CFA_LIST),
        "temperament": ("차분하고 다정하며 느긋한 편이고, 아이·다른 동물과도 잘 지내는 편으로 소개됨", FIFE,
                        "https://fifeweb.org/cats/breeds/british-longhair-shorthair/"),
    },
    "러시안 블루": {
        "origin": ("러시아", WIKIDATA, wd("Q42654")),
        "fife": ("인정 품종(카테고리 4)", FIFE, "https://fifeweb.org/cats/breeds/russian-blue/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("russian-blue")),
        "temperament": ("우아하고 장난기가 있으며 조용한 편으로 소개됨", CFA, cfa("russian-blue")),
        "weight": (f"수컷은 {kg(10)}(10파운드)를 거의 넘지 않고, 암컷은 {kg(5)}~{kg(8)}(5~8파운드)", CFA,
                   cfa("russian-blue")),
        "coat": ("짧고 촘촘하며 부드러운 털", CFA, cfa("russian-blue")),
        "care": ("한 달에 두세 번 빗어 주면 됨", CFA, cfa("russian-blue")),
    },
    "스코티시폴드": {
        "origin": ("스코틀랜드", WIKIDATA, wd("Q42636")),
        "fife": ("FIFe 인정 품종 목록에 없음", FIFE, FIFE_LIST),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("scottish-fold")),
        "temperament": ("다정하고 느긋한 편으로 소개됨", CFA, cfa("scottish-fold")),
        "build": ("중형", CFA, cfa("scottish-fold")),
        "coat": ("장모와 단모가 모두 있음", CFA, cfa("scottish-fold")),
        "care": ("특별한 털 손질이 필요하지 않음", CFA, cfa("scottish-fold")),
        "genetic": ("000319", "000807", "002952", "001244"),
    },
    "아메리칸 쇼트헤어": {
        "origin": ("북아메리카", WIKIDATA, wd("Q7962")),
        "fife": ("FIFe 인정 품종 목록에 없음", FIFE, FIFE_LIST),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("american-shorthair")),
        "temperament": ("성격이 고르고 무던한 편으로 소개됨", CFA, cfa("american-shorthair")),
        "coat": ("짧고 두껍고 고르며 단단한 털", CFA, cfa("american-shorthair")),
        "care": ("매일 빗질해 주기를 권함", CFA, cfa("american-shorthair")),
        "genetic": ("000807", "001244"),
    },
    "레그돌": {
        "origin": ("미국", WIKIDATA, wd("Q42688")),
        "fife": ("인정 품종(카테고리 1, 1991년부터)", FIFE, "https://fifeweb.org/ragdoll/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("ragdoll")),
        "temperament": ("온순하고 차분하며 다정한 편으로 소개됨", CFA, cfa("ragdoll")),
        "weight": (f"다 자란 수컷은 {kg(20)}(20파운드) 이상이 되기도 함", CFA, cfa("ragdoll")),
        "build": ("가장 큰 고양이 품종 가운데 하나이고, 천천히 자라는 품종", FIFE, "https://fifeweb.org/ragdoll/"),
        "coat": ("부드러운 반장모", FIFE, "https://fifeweb.org/ragdoll/"),
        "care": ("털 손질이 많이 필요하지 않음", CFA, cfa("ragdoll")),
        "genetic": ("000807", "002951", "002952", "001244"),
    },
    "먼치킨": {
        "origin": ("미국", WIKIDATA, wd("Q686698")),
        "fife": ("FIFe 인정 품종 목록에 없음", FIFE, FIFE_LIST),
        "cfa": ("CFA 품종 목록에 없음", CFA, CFA_LIST),
        "genetic": ("000319", "002951", "002952", "000807", "000844", "001244"),
    },
    "샴": {
        "origin": ("태국", WIKIDATA, wd("Q42604")),
        "fife": ("인정 품종(카테고리 4)", FIFE, "https://fifeweb.org/cats/breeds/siamese/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("siamese")),
        "temperament": ("활발하고 다정하며 소리 내어 자주 우는 편이고, 원하는 것을 끈질기게 조르기도 한다고 소개됨", CFA,
                        cfa("siamese")),
        "coat": ("짧고 가늘며 윤기 있는 털", CFA, cfa("siamese")),
        "care": ("털이 짧아 특별한 손질 도구가 필요하지 않음", CFA, cfa("siamese")),
        "genetic": ("000807", "001244"),
    },
    "아비시니안": {
        "fife": ("인정 품종(카테고리 4)", FIFE, "https://fifeweb.org/cats/breeds/abyssinian/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("abyssinian")),
        "temperament": ("활동적이고 늘 무언가를 하며 다정한 편으로 소개됨", CFA, cfa("abyssinian")),
        "coat": ("짧은 털, 털 한 올에 여러 색 띠가 있음(틱)", CFA, cfa("abyssinian")),
        "care": ("한 달에 몇 번 빗어 주면 됨", CFA, cfa("abyssinian")),
        "genetic": ("000844", "000881", "001244"),
    },
    "스핑크스": {
        "origin": ("캐나다", WIKIDATA, wd("Q42712")),
        "fife": ("인정 품종(카테고리 4)", FIFE, "https://fifeweb.org/sphynx/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("sphynx")),
        "temperament": ("사람을 좋아하고 다정하며 영리한 편으로 소개됨", FIFE, "https://fifeweb.org/sphynx/"),
        "coat": ("털이 거의 없음(코·귀·꼬리에 짧은 털이 있기도 함)", CFA, cfa("sphynx")),
        "care": ("털이 없어 피부를 돌봐야 함. CFA 는 정기적인 목욕이 필요하다고 하고, FIFe 는 목욕은 피부 기름을 없애 권하지 않고 "
                 "젖은 천으로 부드럽게 닦아 주기를 권함", "CFA·FIFe", "https://fifeweb.org/sphynx/"),
        "genetic": ("000807", "001244"),
    },
    "메인쿤": {
        "origin": ("미국", WIKIDATA, wd("Q42659")),
        "fife": ("인정 품종(카테고리 2)", FIFE, "https://fifeweb.org/cats/breeds/maine-coon/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("maine-coon")),
        "temperament": ("온화하고 느긋하지만 활동적인 편으로 소개됨", CFA, cfa("maine-coon")),
        "weight": (f"다 자란 수컷은 {kg(20)}(20파운드) 이상이 되기도 함", CFA, cfa("maine-coon")),
        "coat": ("두껍고 덥수룩한 털", CFA, cfa("maine-coon")),
        "care": ("일주일에 두세 번 빗어 주면 됨", CFA, cfa("maine-coon")),
        "genetic": ("002389", "002952", "000807", "002165", "000844", "001244"),
    },
    "노르웨이 숲": {
        "origin": ("노르웨이", WIKIDATA, wd("Q42667")),
        "fife": ("인정 품종(카테고리 2)", FIFE, "https://fifeweb.org/cats/breeds/norwegian-forest-cat/"),
        "cfa": ("인정 품종(CFA 품종 목록에 있음)", CFA, cfa("norwegian-forest-cat")),
        "temperament": ("활발하고 다정한 편으로 소개됨", CFA, cfa("norwegian-forest-cat")),
        "weight": (f"다 자라면 수컷 {kg(12)}~{kg(16)}(12~16파운드), 암컷 {kg(9)}~{kg(12)}(9~12파운드)", CFA,
                   cfa("norwegian-forest-cat")),
        "coat": ("이중모", CFA, cfa("norwegian-forest-cat")),
        "genetic": ("000420", "000319", "000844"),
    },
}

# OMIA 에서 찾아봤지만 P·LP/P 기록이 없는 품종(VUS·평가 전 기록만 있거나 없음). 브리티시 롱헤어는 찾아보지 않았다
OMIA_NONE = ("터키시 앙고라", "브리티시 쇼트헤어", "러시안 블루")
OMIA_NONE_TEXT = ("OMIA 에서 이 품종 이름으로 병원성(P·LP/P)으로 분류된 원인 변이가 있는 유전 질환 기록을 찾지 못함. "
                  "질환이 없다는 뜻은 아님")

# 공고 품종 원문·흔한 표기 → 품종 이름 (띄어쓰기는 코드가 무시한다)
ALIASES = {
    "페르시안": ("페르시안 친칠라", "페르시안-페르시안 친칠라", "페르시안 고양이", "페르시아 고양이"),
    "터키시 앙고라": ("터키쉬 앙고라", "터키쉬 앙골라", "앙고라"),
    "브리티시 쇼트헤어": ("브리티쉬 쇼트헤어", "브리티시 숏헤어", "브리티쉬 숏헤어"),
    "브리티시 롱헤어": ("브리티쉬롱헤어", "브리티쉬 롱헤어"),
    "러시안 블루": (),
    "스코티시폴드": ("스코티쉬 폴드", "스코티쉬폴드"),
    "아메리칸 쇼트헤어": ("아메리칸 숏헤어", "아메리칸숏헤어"),
    "레그돌": ("랙돌", "래그돌"),
    "먼치킨": (),
    "샴": ("샴고양이", "샴 고양이", "시암"),
    "아비시니안": (),
    "스핑크스": (),
    "메인쿤": ("메인 쿤",),
    "노르웨이 숲": ("노르웨이숲", "노르웨이 숲 고양이", "노르웨이지안 포레스트"),
}

# 품종 자료 대신 쓰는 안내 문구(12-08 사용자 확정). 공고 품종 원문 → 안내
POLICY = {
    "한국 고양이": ("한국 고양이(코리안 숏헤어)는 우리나라에서 흔히 함께 사는 집고양이를 부르는 이름. 국제 고양이 단체가 인정한 "
                "품종이 아니고 나라에서 정한 품종 기록도 없어 정해진 크기·성격 기준이 없음. 생김새와 성격은 아이마다 다름",
                ("한국고양이", "코리안 숏헤어", "코리안숏헤어", "코숏")),
    "믹스묘": ("믹스묘는 여러 혈통이 섞였거나 혈통을 알 수 없는 고양이라 품종 기준(크기·성격·수명)이 없음. 아이마다 다름",
            ("믹스", "믹스 고양이", "혼합")),
    "품종 미기재": ("공고에 품종이 따로 적혀 있지 않아 품종 기준이 없음. 아이마다 다름", ("기타", "고양이")),
}


def build() -> dict:
    breeds = {}
    for name, f in CATS.items():
        fields = {k: {"value": v[0], "source": v[1], "url": v[2]} for k, v in f.items() if k != "genetic"}
        if f.get("genetic"):
            ids = f["genetic"]
            fields["genetic"] = {
                "value": "OMIA 에 이 품종 고양이에서 원인 변이가 확인된 유전 질환으로 기록됨: "
                         + ", ".join(DISEASE[i] for i in ids)
                         + ". 그 품종 고양이가 모두 이 질환이 있다는 뜻은 아니지만, 이런 부분이 약할 수 있으니"
                         " 평소 주의 깊게 살피고 보살펴 주면 좋음",
                "source": OMIA, "url": omia(ids[0])}
        elif name in OMIA_NONE:
            fields["genetic"] = {"value": OMIA_NONE_TEXT, "source": OMIA, "url": "https://omia.org/browse/"}
        breeds[name] = {"aliases": list(ALIASES.get(name, ())), "fields": fields}
    return {
        "built": date.today().isoformat(),
        "sources": {
            WIKIDATA: "Wikidata (CC0) 원산지 P495",
            FIFE: "FIFe(국제고양이연맹) 공식 품종 목록·품종 소개, 사실·요약만",
            CFA: "CFA(미국 고양이애호가협회) 품종 페이지, 사실·요약만",
            OMIA: "OMIA (Online Mendelian Inheritance in Animals, 시드니대), 원인 변이 분류 P·LP/P 만",
        },
        "breeds": breeds,
        "policy": {k: {"value": v[0], "aliases": list(v[1])} for k, v in POLICY.items()},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    data = build()
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"고양이 {len(data['breeds'])}종 + 안내 {len(data['policy'])}개 → {args.out}")


if __name__ == "__main__":
    main()
