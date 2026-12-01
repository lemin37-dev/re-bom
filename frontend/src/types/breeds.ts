import type { SearchSpecies } from './filters'

/** 품종 필터 한 항목 (검색 API `/breeds`). count 는 이 품종인 보호 중인 아이 수, similarCount 는 이 품종을 닮은 보호 중 믹스견 수 */
export type BreedOption = { name: string; count: number; similarCount: number }

/** 탭(종)별 품종 목록. 고양이는 닮은 품종 태그가 없어 similarCount 가 0 */
export type BreedCatalog = { species: SearchSpecies; breeds: BreedOption[] }
