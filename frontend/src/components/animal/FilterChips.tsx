'use client'

import { filterChips } from '@/lib/animal'
import { useSearch } from '@/providers/SearchProvider'
import { wideChip } from './PhotoTagChips'
import type { Animal } from '@/types/animal'

/**
 * 공고 카드의 조건 칩 (크기 · 털색 계열 · 성별 · 중성화). 검색 조건 창과 같은 묶음이라 사진 태그 칩과 따로 보입니다.
 * 지금 고른 조건과 같은 칩은 강조합니다.
 */
export function FilterChips({ animal }: { animal: Animal }) {
  const { filters } = useSearch()
  const chips = filterChips(animal)
  if (!chips.length) return null
  const picked = (key: string, value: string) => {
    const v = filters[key as keyof typeof filters]
    return key === 'size' ? v.startsWith(value) : v === value
  }
  return <span className="filter-tags" aria-label="조건">
    {chips.map(c => {
      const matched = picked(c.key, c.value)
      return <span key={`${c.key}-${c.label}`} className={`${c.key} ${matched ? 'matched' : ''} ${wideChip(c.label) ? 'wide' : ''}`}>{c.label}</span>
    })}
  </span>
}
