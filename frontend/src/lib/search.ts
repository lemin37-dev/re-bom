import type { AnimalSearchParams } from '@/lib/api'
import type { Animal } from '@/types/animal'
import { filterKeys, filtersFor } from '@/data/filters'
import type { Filters, SearchSpecies, SortOption } from '@/types/filters'
import type { QueryRewrite, RewriteConditions } from '@/types/rewrite'
import { TAG_MATCH_ORDER } from '@/types/tags'

/** 화면의 지역 묶음 → 시·도 이름에 들어가는 단어 */
const REGION_WORDS: Record<string, string[]> = {
  '서울·경기': ['서울', '경기'],
  인천: ['인천'],
  강원: ['강원'],
  충청: ['충청', '충북', '충남', '대전', '세종'],
  전라: ['전라', '전북', '전남', '광주'],
  경상: ['경상', '경북', '경남', '부산', '대구', '울산'],
  제주: ['제주'],
}

/** 사진으로 찾을 때 사진이 대신 보는 조건(생김새). 조건 창에서 고를 수 없고 API 로 보내지 않습니다 (12-01 결정) */
export const PHOTO_COVERED_FILTERS = ['breed', 'color'] as const

/** 검색 탭 + 생활 조건 → 검색 API 조건. 탭에 없는 조건(고양이의 크기)은 보내지 않습니다.
 * photo: 사진으로 찾으면 품종·털색은 사진이 대신 보므로 보내지 않습니다(털·귀·눈매 태그도 SearchProvider 에서 뺌). */
export function filtersToParams(species: SearchSpecies, filters: Filters, photo = false): AnimalSearchParams {
  const p: AnimalSearchParams = { species }
  if (filters.region !== '전국') p.region = REGION_WORDS[filters.region]
  if (filters.gender === '수컷') p.sex = 'M'
  else if (filters.gender === '암컷') p.sex = 'F'
  if (filters.neuter === '중성화 함') p.neuter = 'Y'
  else if (filters.neuter === '중성화 안 함') p.neuter = 'N'
  if (filters.color !== '무관' && !photo) p.color = filters.color === '기타' ? '기타' : `${filters.color}계열`
  if (filters.breed !== '무관' && !photo) {
    p.breed = filters.breed
    if (filters.withSimilar === 'Y') p.withSimilar = true
  }
  if (!filterKeys[species].includes('size')) return p
  // 크기: Silver size 경계와 같게 몸무게(weight_kg, 범위는 큰 값)로 거름
  if (filters.size.startsWith('소형')) p.weightLt = 10
  else if (filters.size.startsWith('중형')) { p.weightMin = 10; p.weightLt = 25 }
  else if (filters.size.startsWith('대형')) p.weightMin = 25
  return p
}

export function sortToParam(sort: SortOption): AnimalSearchParams['sort'] {
  return sort === '공고 종료 임박 순' ? 'notice_end' : 'latest'
}

/** '입양 가능 먼저'를 켰을 때 이미 불러온 목록 안에서 입양 가능한 아이를 앞으로 (순서는 유지).
 * 태그로 검색했으면 태그 단계(모두 맞음 → 일부 → 정보 없음 → 다름) 안에서만 올립니다. */
export function availableFirstOrder(list: Animal[], isAvailable: (a: Animal) => boolean) {
  const rank = (a: Animal) => (a.tagMatch ? TAG_MATCH_ORDER.indexOf(a.tagMatch) : 0)
  return [...list].sort((a, b) => rank(a) - rank(b) || Number(isAvailable(b)) - Number(isAvailable(a)))
}

const SIZE_OPTION = { small: '소형 10kg 미만', medium: '중형 10~25kg', large: '대형 25kg 이상' } as const
const SEX_OPTION = { M: '수컷', F: '암컷' } as const
const NEUTER_OPTION = { Y: '중성화 함', N: '중성화 안 함' } as const

export type SearchConditions = { species: SearchSpecies; filters: Filters; tags: string[] }

/**
 * 문장에서 뽑은 조건(Query Rewrite)을 지금 탭·조건·태그 위에 덮어씁니다. 뽑힌 칸만 바꾸고 나머지는 그대로 둡니다.
 * 조건 창은 지역·털색을 하나만 고르므로 첫 번째 값만 씁니다. 품종은 '같은·닮은'이 붙었을 때만(breedMode similar) 닮은 믹스견도 함께 찾습니다.
 * photo: 사진으로 찾으면 생김새(품종·털색·털·귀·눈매)는 사진이 대신 보므로 문장에서 뽑혀도 넣지 않습니다.
 */
export function applyRewrite({ conditions: c }: Pick<QueryRewrite, 'conditions'>, current: SearchConditions, photo = false): SearchConditions {
  const species = c.species ?? current.species
  const changed = species !== current.species
  const base = changed ? filtersFor(species, current.filters) : current.filters
  const filters: Filters = { ...base }
  const region = Object.entries(REGION_WORDS).find(([, words]) => c.regions.some(r => words.includes(r)))?.[0]
  if (region) filters.region = region
  if (c.sex) filters.gender = SEX_OPTION[c.sex]
  if (c.neuter) filters.neuter = NEUTER_OPTION[c.neuter]
  if (c.size && filterKeys[species].includes('size')) filters.size = SIZE_OPTION[c.size]
  if (c.breed && !photo) { filters.breed = c.breed; filters.withSimilar = species === 'dog' && c.breedMode !== 'exact' ? 'Y' : '' }
  if (c.colors.length && !photo) filters.color = c.colors[0] === '기타' ? '기타' : c.colors[0].replace('계열', '')
  const kept = changed ? [] : current.tags
  // 뽑힌 태그는 API 가 이 탭(문장에 축종이 있으면 그 축종)의 태그 세트에서만 고릅니다
  const tags = photo ? kept : [...new Set([...kept, ...c.tags])]
  return { species, filters, tags }
}

/** applyRewrite 의 반대: 지금 왼쪽 목록에 적용된 조건 → 챗봇이 이어받을 조건. 챗봇은 이 값 위에 이번 말을 합친다 */
export function toRewriteConditions({ species, filters: f, tags }: SearchConditions, exclude: string[], photo = false): RewriteConditions {
  const sizeOf = (Object.entries(SIZE_OPTION) as [RewriteConditions['size'] & string, string][]).find(([, v]) => v === f.size)?.[0] ?? null
  const breed = f.breed !== '무관' && !photo ? f.breed : null
  return {
    species: null,
    regions: f.region !== '전국' ? REGION_WORDS[f.region] ?? [] : [],
    sex: f.gender === '수컷' ? 'M' : f.gender === '암컷' ? 'F' : null,
    neuter: f.neuter === '중성화 함' ? 'Y' : f.neuter === '중성화 안 함' ? 'N' : null,
    size: filterKeys[species].includes('size') ? sizeOf : null,
    breed,
    breeds: breed ? [breed] : [],
    breedMode: breed ? (f.withSimilar === 'Y' ? 'similar' : 'exact') : null,
    exclude,
    colors: f.color !== '무관' && !photo ? [f.color === '기타' ? '기타' : `${f.color}계열`] : [],
    tags: photo ? [] : tags,
  }
}
