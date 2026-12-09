import type { FilterKey, Filters, SearchSpecies, SortOption } from '@/types/filters'

export const allFilters: Filters = { region: [], breed: '무관', withSimilar: '', size: '무관', gender: '무관', neuter: '무관', color: [] }
/** 첫 검색 조건. 실제 공고 수가 적은 조건으로 시작하면 결과가 비기 쉬워 모두 '무관'에서 시작합니다. */
export const initialFilters: Filters = allFilters
export const initialSpecies: SearchSpecies = 'dog'

export const speciesTabs: { key: SearchSpecies; label: string }[] = [
  { key: 'dog', label: '강아지' },
  { key: 'cat', label: '고양이' },
]

/** 탭마다 보여 줄 조건. 크기는 강아지만 (고양이는 몸무게 차이가 작아 나누지 않음). withSimilar 는 품종 칸 안의 체크 */
export const filterKeys: Record<SearchSpecies, Exclude<FilterKey, 'withSimilar'>[]> = {
  dog: ['region', 'breed', 'size', 'gender', 'neuter', 'color'],
  cat: ['region', 'breed', 'gender', 'neuter', 'color'],
}

export const filterLabels: Record<Exclude<FilterKey, 'withSimilar'>, string> = { region: '지역', breed: '품종', size: '크기', gender: '성별', neuter: '중성화', color: '털색계열' }
/** 하나만 고르는 조건의 선택지. 품종(/breeds → BreedSelect)·지역(/regions → SidoSelect)은 탭마다 API 에서 받고, 털색은 COLOR_GROUPS */
export const filterOptions: Record<'size' | 'gender' | 'neuter', string[]> = {
  /** Silver size 와 같은 경계: 10kg 미만 · 10~25kg 미만 · 25kg 이상 */
  size: ['무관', '소형 10kg 미만', '중형 10~25kg', '대형 25kg 이상'],
  gender: ['무관', '수컷', '암컷'],
  neuter: ['무관', '중성화 함', '중성화 안 함'],
}

/** 털색 계열: 검색 API color·챗봇 colors 값 그대로 (DBML color_group). 여러 개 고름 */
export const COLOR_GROUPS = ['흰색계열', '검정계열', '갈색계열', '노랑계열', '회색계열', '기타'] as const
/** 조건 창 단추에 보일 이름: '흰색계열' → '흰색' (제목이 '털색계열'이라 줄임) */
export const colorLabel = (group: string) => group.replace('계열', '')

/** 탭을 바꿀 때 그 탭에 없는 조건(고양이의 크기)과 종마다 값이 다른 품종은 '무관'으로 되돌립니다. */
export function filtersFor(species: SearchSpecies, filters: Filters): Filters {
  const keys: FilterKey[] = filterKeys[species]
  const keep = (k: FilterKey) => keys.includes(k) && k !== 'breed'
  return Object.fromEntries((Object.keys(filters) as FilterKey[]).map(k => [k, keep(k) ? filters[k] : allFilters[k]])) as Filters
}

/** 칩·요약에 보일 조건 값. 품종은 닮은 믹스견을 함께 보면 '+ 닮은 믹스견'을 붙이고, 앱 요약(short)의 크기는 '소형'처럼 앞 낱말만.
 * 지역·털색은 여러 개라 이어 붙이고, 앱 요약은 '서울 외 2'처럼 줄입니다 */
export function filterText(key: Exclude<FilterKey, 'withSimilar'>, filters: Filters, short = false) {
  if (key === 'region' || key === 'color') {
    const names = key === 'color' ? filters.color.map(colorLabel) : filters.region
    if (!names.length) return key === 'region' ? '전국' : '무관'
    return short && names.length > 1 ? `${names[0]} 외 ${names.length - 1}` : names.join('·')
  }
  if (key === 'breed' && filters.breed !== '무관' && filters.withSimilar === 'Y') return `${filters.breed} + 닮은 믹스견`
  return short && key === 'size' ? filters.size.split(' ')[0] : filters[key]
}

export const sortOptions: SortOption[] = ['최신 공고 순', '공고 종료 임박 순']

/** 문장 입력칸 안내 문구. 탭마다 따로 (웹은 한 줄이라 짧게) */
export const searchPlaceholders: Record<SearchSpecies, { web: string; app: string }> = {
  dog: { web: '아파트에서 함께 지낼, 조용하고 산책을 좋아하는 중형견', app: '아파트에서 함께 지낼, 조용하고 산책을 좋아하는 친구' },
  cat: { web: '원룸에서 함께 지낼, 조용하고 사람 손길을 좋아하는 고양이', app: '원룸에서 함께 지낼, 조용하고 사람 손길을 좋아하는 고양이' },
}

/** 검색 첫 화면의 추천 문장. 탭마다 따로 */
export const searchSuggestions: Record<SearchSpecies, string[]> = {
  dog: ['사람을 잘 따르는 온순한 아이', '아파트에서 키울 소형견', '산책을 좋아하는 활발한 아이'],
  cat: ['사람 손길을 좋아하는 고양이', '처음 키우는 고양이', '조용하고 얌전한 아이'],
}

/** 추천 문장에 맞춰 함께 바꿀 조건 */
export function filtersForSuggestion(text: string, filters: Filters): Filters {
  if (text.includes('소형견')) return { ...filters, size: '소형 10kg 미만' }
  return filters
}

/** '더 만나기' 한 번에 더 불러올 수. 첫 화면과 같은 수만큼 늘린다(12-08, 8 → 20) */
export const PAGE_SIZE = 20
/** 첫 화면에 불러올 수. 그 뒤는 PAGE_SIZE(20)씩 더 불러옴 (12-01 결정: 기본 노출 최소 20건과 맞춤) */
export const FIRST_PAGE_SIZE = 20
