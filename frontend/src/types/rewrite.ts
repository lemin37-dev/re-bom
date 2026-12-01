import type { SearchSpecies } from './filters'

/** 검색 API `/query/rewrite`: 검색창 문장 → 필터 조건 + 남은 문장. source 가 fallback 이면 조건 없이 원문 그대로 */
export type RewriteConditions = {
  species: SearchSpecies | null
  /** 시·도 (예: '경기') */
  regions: string[]
  sex: 'M' | 'F' | null
  neuter: 'Y' | 'N' | null
  size: 'small' | 'medium' | 'large' | null
  /** 첫 품종 (조건 창은 품종 하나). 강아지 62종 또는 고양이 공고 품종 */
  breed: string | null
  /** 뽑은 품종 전부 */
  breeds: string[]
  /** exact = 그 품종만, similar = 닮은 믹스견까지 ('같은·처럼·닮은'·믹스견이 붙은 문장) */
  breedMode: 'exact' | 'similar' | null
  /** 원하지 않는 것 ('피부병 없이' → 피부병). 검색 API exclude 로 보내면 순위를 내림 */
  exclude: string[]
  /** 털색 계열 (예: '흰색계열') */
  colors: string[]
  /** 사진 태그 코드 (털·귀·눈매) */
  tags: string[]
}
export type QueryRewrite = { conditions: RewriteConditions; restText: string; source: 'model' | 'fallback'; reason: string | null }
