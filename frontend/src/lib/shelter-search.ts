import type { ShelterSummary } from '@/types/animal'

const REGION_ALIASES = [
  ['서울', '서울시', '서울특별시'],
  ['부산', '부산시', '부산광역시'],
  ['대구', '대구시', '대구광역시'],
  ['인천', '인천시', '인천광역시'],
  ['대전', '대전시', '대전광역시'],
  ['울산', '울산시', '울산광역시'],
  ['세종', '세종시', '세종특별자치시'],
  ['경기', '경기도'],
  ['강원', '강원도', '강원특별자치도'],
  ['충북', '충청북도'],
  ['충남', '충청남도'],
  ['전북', '전라북도', '전북특별자치도'],
  ['전남광주통합특별시', '전남광주', '전남·광주', '전남', '전라남도', '광주', '광주시', '광주광역시'],
  ['경북', '경상북도'],
  ['경남', '경상남도'],
  ['제주', '제주도', '제주특별자치도'],
]

const normalize = (value: string) =>
  value.normalize('NFKC').toLowerCase().replace(/\s+/g, '')

function regionKey(value: string) {
  const token = normalize(value)
  return REGION_ALIASES.find(group => group.includes(token))?.[0]
}

function districtKey(value: string) {
  return normalize(value).replace(/[시군구]$/, '')
}

function matchesRegion(s: ShelterSummary, token: string) {
  const key = regionKey(token)
  return !!key && regionKey(s.sido ?? '') === key
}

function matchesDistrict(s: ShelterSummary, token: string) {
  return (s.sigungu ?? '').split(/\s+/).some(part =>
    !!part && districtKey(part) === districtKey(token)
  )
}

export function searchShelters<T extends ShelterSummary & { aliases?: string[] }>(
  shelters: T[],
  keyword: string,
): T[] {
  const tokens = keyword.trim().split(/\s+/).filter(Boolean).map(normalize)

  if (!tokens.length) return shelters

  const districtTokens = new Set(tokens.filter(token =>
    shelters.some(s => matchesDistrict(s, token))
  ))

  const regionTokens = new Set(tokens.filter(token =>
    !districtTokens.has(token) && !!regionKey(token)
  ))

  return shelters.filter(s =>
    tokens.every(token => {
      if (districtTokens.has(token)) {
        return matchesDistrict(s, token)
      }

      if (regionTokens.has(token)) {
        return matchesRegion(s, token)
      }

      const fields = [s.name, s.addr, s.sido, s.sigungu, ...(s.aliases ?? [])]

      return fields.some(value =>
        normalize(value ?? '').includes(token)
      )
    })
  )
}
