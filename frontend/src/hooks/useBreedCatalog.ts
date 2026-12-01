'use client'

import { useEffect, useState } from 'react'
import { speciesTabs } from '@/data/filters'
import { fetchBreedCatalog } from '@/lib/api'
import type { BreedCatalog } from '@/types/breeds'
import type { SearchSpecies } from '@/types/filters'

type Catalogs = Record<SearchSpecies, BreedCatalog>

// 강아지·고양이 품종 목록을 한 번에 받아 둡니다 (useTagCatalogs 와 같은 방식).
let cached: Promise<Catalogs> | null = null

function load(): Promise<Catalogs> {
  return Promise.all(speciesTabs.map(s => fetchBreedCatalog(s.key)))
    .then(list => Object.fromEntries(list.map(c => [c.species, c])) as Catalogs)
}

/** 종별 품종 목록. 불러오기 전이거나 실패하면 null (품종 조건을 '무관'만 보여 줌) */
export function useBreedCatalogs() {
  const [catalogs, setCatalogs] = useState<Catalogs | null>(null)
  useEffect(() => {
    let alive = true
    cached ??= load().catch(e => { cached = null; throw e })
    cached.then(c => { if (alive) setCatalogs(c) }).catch(() => {})
    return () => { alive = false }
  }, [])
  return catalogs
}
