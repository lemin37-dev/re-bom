'use client'

import { useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { useBreedCatalogs } from '@/hooks/useBreedCatalog'
import type { BreedOption } from '@/types/breeds'
import type { SearchSpecies } from '@/types/filters'

/**
 * 조건 창의 품종 고르기: 이름 검색 → 품종 하나 고르기 → (닮은 믹스견이 있는 품종이면) '닮은 믹스견도 함께 보기' 체크.
 * 체크는 기본 꺼져 있고, 켜면 사진으로 그 품종을 닮은 믹스견도 결과에 함께 나옵니다. 보호 중인 아이가 없는 품종은 흐리게 둡니다.
 */
export function BreedSelect({ species, breed, withSimilar, onChange }: {
  species: SearchSpecies
  breed: string
  withSimilar: boolean
  onChange: (breed: string, withSimilar: boolean) => void
}) {
  const catalogs = useBreedCatalogs()
  const [text, setText] = useState('')
  const list = catalogs?.[species].breeds ?? []
  const word = text.trim()
  const picked = list.find(b => b.name === breed)

  const option = (b: Pick<BreedOption, 'name' | 'count'>) => {
    const on = breed === b.name
    return <button key={b.name} type="button" className={on ? 'selected' : ''} disabled={!on && b.count === 0}
      onClick={() => onChange(b.name, on && withSimilar)}>{b.name}{b.name !== '무관' && <small>{b.count}</small>}{on && <Icon name="check" size={13} />}</button>
  }

  return <div className="breed-select">
    <div className="option-buttons">{option({ name: '무관', count: 1 })}</div>
    {list.length > 0 && <>
      <input className="breed-search" value={text} onChange={e => setText(e.target.value)} placeholder="품종 이름으로 찾기" aria-label="품종 이름으로 찾기" />
      <div className="breed-lists option-buttons">{list.filter(b => !word || b.name.includes(word)).map(b => option(b))}</div>
    </>}
    {picked && picked.similarCount > 0 && <label className="breed-similar">
      <input type="checkbox" checked={withSimilar} onChange={e => onChange(breed, e.target.checked)} />
      {picked.name}을(를) 닮은 믹스견도 함께 보기<small>{picked.similarCount}마리</small>
    </label>}
  </div>
}
