import type { FilterKey, Filters, SearchSpecies, SortOption } from '@/types/filters'

export const allFilters: Filters = { region: '전국', size: '무관', gender: '무관' }
/** 첫 검색 조건. 실제 공고 수가 적은 조건으로 시작하면 결과가 비기 쉬워 모두 '무관'에서 시작합니다. */
export const initialFilters: Filters = allFilters
export const initialSpecies: SearchSpecies = 'dog'

export const speciesTabs: { key: SearchSpecies; label: string }[] = [
  { key: 'dog', label: '강아지' },
  { key: 'cat', label: '고양이' },
]

/** 탭마다 보여 줄 조건. 크기는 강아지만 (고양이는 몸무게 차이가 작아 나누지 않음) */
export const filterKeys: Record<SearchSpecies, FilterKey[]> = {
  dog: ['region', 'size', 'gender'],
  cat: ['region', 'gender'],
}

export const filterLabels: Record<FilterKey, string> = { region: '지역', size: '크기', gender: '성별' }
export const filterOptions: Record<FilterKey, string[]> = {
  region: ['전국', '서울·경기', '인천', '강원', '충청', '전라', '경상', '제주'],
  /** Silver size 와 같은 경계: 10kg 미만 · 10~25kg 미만 · 25kg 이상 */
  size: ['무관', '소형 10kg 미만', '중형 10~25kg', '대형 25kg 이상'],
  gender: ['무관', '수컷', '암컷'],
}

/** 탭에 없는 조건은 '무관'으로 되돌립니다 (고양이 탭으로 옮기면 크기 조건이 남지 않게). */
export function filtersFor(species: SearchSpecies, filters: Filters): Filters {
  const keys = filterKeys[species]
  return Object.fromEntries((Object.keys(filters) as FilterKey[]).map(k => [k, keys.includes(k) ? filters[k] : allFilters[k]])) as Filters
}

export const sortOptions: SortOption[] = ['최신 공고 순', '공고 종료 임박 순']

/** 검색 첫 화면의 추천 문장. 탭마다 따로 */
export const searchSuggestions: Record<SearchSpecies, string[]> = {
  dog: ['사람을 잘 따르는 온순한 아이', '아파트에서 키울 소형견', '산책을 좋아하는 활발한 아이'],
  cat: ['사람을 잘 따르는 온순한 아이', '처음 키우는 고양이', '조용하고 얌전한 아이'],
}

/** 추천 문장에 맞춰 함께 바꿀 조건 */
export function filtersForSuggestion(text: string, filters: Filters): Filters {
  if (text.includes('소형견')) return { ...filters, size: '소형 10kg 미만' }
  return filters
}

export const PAGE_SIZE = 8
