import type { SearchSpecies } from './filters'

/** 지역 필터 한 항목 (검색 API `/regions`). name 은 짧은 시·도 이름(예: 충남), count 는 그 시·도의 보호 중인 아이 수 */
export type RegionOption = { name: string; count: number }

/** 탭(종)별 시·도 16개. 순서는 API 가 정함 */
export type RegionCatalog = { species: SearchSpecies; regions: RegionOption[] }
