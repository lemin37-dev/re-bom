'use client'

import { speciesTabs } from '@/data/filters'
import { useSearch } from '@/providers/SearchProvider'

/** 검색 탭: 강아지 · 고양이. 탭마다 목록·조건·태그가 따로입니다. */
export function SpeciesTabs({ compact = false }: { compact?: boolean }) {
  const { species, chooseSpecies } = useSearch()
  return <div className={`species-tabs ${compact ? 'compact' : ''}`} role="tablist" aria-label="찾을 동물">
    {speciesTabs.map(t => <button key={t.key} type="button" role="tab" aria-selected={species === t.key}
      className={species === t.key ? 'on' : ''} onClick={() => chooseSpecies(t.key)}>{t.label}</button>)}
  </div>
}
