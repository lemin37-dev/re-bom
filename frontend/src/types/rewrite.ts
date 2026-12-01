import type { SearchSpecies } from './filters'

/** 검색 API `/query/rewrite`: 검색창 문장 → 필터 조건 + 남은 문장. source 가 fallback 이면 조건 없이 원문 그대로 */
export type RewriteConditions = {
  species: SearchSpecies | null
  /** 시·도 (예: '경기') */
  regions: string[]
  sex: 'M' | 'F' | null
  neuter: 'Y' | 'N' | null
  size: 'small' | 'medium' | 'large' | null
  /** 강아지 62종 또는 고양이 공고 품종. 닮은 믹스견도 함께 찾음 */
  breed: string | null
  /** 털색 계열 (예: '흰색계열') */
  colors: string[]
  /** 사진 태그 코드 (털·귀·눈매) */
  tags: string[]
}
export type QueryRewrite = { conditions: RewriteConditions; restText: string; source: 'model' | 'fallback'; reason: string | null }
