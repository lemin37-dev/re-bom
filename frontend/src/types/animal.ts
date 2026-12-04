import type { RankDebug } from './rank'
import type { PhotoTag, TagMatch } from './tags'

/** 매칭 이유 한 줄: [표시 문구, 근거 출처('문장' | '사진' | '조건')] */
export type MatchReason = [label: string, source: string]

export type Species = 'dog' | 'cat' | 'etc'

export type SizeLabel = '소형' | '중형' | '대형'

/** 공고의 보호소 정보 (검색 API `shelter`) */
export type AnimalShelter = {
  lat?: number | null
  lng?: number | null
  coordinateStatus?: string | null
  facilityType?: string | null
  weekdayOpenTime?: string | null
  weekdayCloseTime?: string | null
  weekendOpenTime?: string | null
  weekendCloseTime?: string | null
  closedDays?: string | null
  regNo: string | null
  name: string
  tel: string | null
  /** 시·군·구까지만 (샘플은 상세 주소를 지움) */
  addr: string | null
  sido: string | null
  sigungu: string | null
}

/** 보호센터 목록 한 줄 (검색 API `/shelters`) */
export type ShelterSummary = AnimalShelter & { regNo: string; animalCount: number }

/**
 * 화면에서 쓰는 동물 정보. 검색 API 응답을 `lib/api.ts`의 toAnimal()로 바꿔 만듭니다.
 * score·reasons·distance는 임베딩·태깅·위치 검색이 붙으면 채워지며, 없으면 화면에서 숨깁니다.
 */
export type Animal = {
  /** 구조번호 desertionNo */
  id: string
  noticeNo: string | null
  species: Species
  cat: boolean
  /** 품종 (예: 믹스견, 한국 고양이) */
  kind: string
  /** 수컷 / 암컷 / 성별 미상 */
  gender: string
  /** 출생 연도 (Silver birth_year). 나이(살)·60일 미만은 화면에 쓰지 않음 */
  birthYear: number | null
  /** Silver weight_kg (범위는 큰 값) */
  kg: number | null
  /** 예: '9kg' · '체중 미상' */
  weightLabel: string
  /** Silver size(small/medium/large)를 한국어로. 개만 값이 있고, 없으면 null (화면에서 숨김) */
  size: SizeLabel | null
  color: string
  /** 털색 계열 (털색 필터와 같은 값, 예: ['흰색계열']) */
  colorGroups: string[]
  /** 중성화 여부 문구 */
  care: string
  /** 중성화 코드 Y / N / U */
  neutered: 'Y' | 'N' | 'U'
  /** 원문 상태 (보호중, 종료(입양) …) */
  state: string
  protectedNow: boolean
  happenDate: string | null
  happenPlace: string | null
  noticeStart: string | null
  noticeEnd: string | null
  center: string
  shelter: AnimalShelter
  /** 공고 특징 문장 (specialMark) 원문 */
  quote: string
  /** 한 줄 소개: 검색에 쓰는 정리된 카드 글. 없으면 빈 문자열 → 카드는 quote(원문)를 보임 */
  intro: string
  photos: string[]
  /** 사진 태그 (털 · 귀 모양 · 눈매). 카드에 칩으로 보여 줌 */
  photoTags: PhotoTag[]
  /** 태그를 골라 검색했을 때 이 아이의 단계. 태그 없이 검색하면 null */
  tagMatch: TagMatch | null
  /** API 를 REBOM_ENV=dev 로 띄웠을 때만: 순위 근거 (prod 에서는 없음) */
  rank?: RankDebug
  // 상세에서만 오는 값
  healthCheck?: string | null
  vaccinationCheck?: string | null
  sociality?: string | null
  healthNote?: string | null
  endReason?: string | null
  // 아직 API에 없는 값
  score?: number
  reasons?: MatchReason[]
  distance?: number
  // 사진이 없을 때 쓰는 일러스트 색
  coat: string
  ear: string
  bg: string
}
