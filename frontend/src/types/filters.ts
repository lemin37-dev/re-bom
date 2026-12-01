/** 검색 탭. 강아지·고양이를 나눠 찾습니다 (기타 축종은 검색하지 않음). */
export type SearchSpecies = 'dog' | 'cat'

export type Filters = {
  region: string
  size: string
  gender: string
}

export type FilterKey = keyof Filters

export type SortOption = '최신 공고 순' | '공고 종료 임박 순'
