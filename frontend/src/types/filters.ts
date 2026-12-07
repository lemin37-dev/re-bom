/** 검색 탭. 강아지·고양이를 나눠 찾습니다 (기타 축종은 검색하지 않음). */
export type SearchSpecies = 'dog' | 'cat'

export type Filters = {
  /** 짧은 시·도 이름 여러 개 (검색 API /regions, 챗봇과 같은 16개, 예: 전남·광주). [] 면 전국 */
  region: string[]
  /** '무관' 또는 품종 이름 */
  breed: string
  /** 'Y' 면 고른 품종을 사진으로 닮은 믹스견도 함께 (조건 창의 체크, 칩은 품종 칸에 붙여 보임) */
  withSimilar: string
  size: string
  gender: string
  neuter: string
  /** 털색 계열 여러 개 (흰색계열 … 기타, 검색 API color 값). [] 면 무관. 보조 필터: 다른 털색은 빼고 털색 정보가 없는 아이는 남김 */
  color: string[]
}

export type FilterKey = keyof Filters

export type SortOption = '최신 공고 순' | '공고 종료 임박 순'
