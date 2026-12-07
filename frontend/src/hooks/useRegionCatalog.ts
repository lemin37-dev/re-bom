'use client'

import { useEffect, useState } from 'react'
import { speciesTabs } from '@/data/filters'
import { fetchRegionCatalog } from '@/lib/api'
import type { RegionCatalog } from '@/types/regions'
import type { SearchSpecies } from '@/types/filters'

type Catalogs = Record<SearchSpecies, RegionCatalog>

// 강아지·고양이 시·도 목록을 한 번에 받아 둡니다 (useBreedCatalogs 와 같은 방식).
let cached: Promise<Catalogs> | null = null

function load(): Promise<Catalogs> {
  return Promise.all(speciesTabs.map(s => fetchRegionCatalog(s.key)))
    .then(list => Object.fromEntries(list.map(c => [c.species, c])) as Catalogs)
}

/** 종별 시·도 목록. 불러오기 전이거나 실패하면 null (지역 조건을 '전국'만 보여 줌) */
export function useRegionCatalogs() {
  const [catalogs, setCatalogs] = useState<Catalogs | null>(null)
  useEffect(() => {
    let alive = true
    cached ??= load().catch(e => { cached = null; throw e })
    cached.then(c => { if (alive) setCatalogs(c) }).catch(() => {})
    return () => { alive = false }
  }, [])
  return catalogs
}
