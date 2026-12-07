'use client'

import { useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { useRegionCatalogs } from '@/hooks/useRegionCatalog'
import type { SearchSpecies } from '@/types/filters'

/**
 * 조건 창의 지역 고르기: '전국' 또는 시·도 여러 개. 이름 검색으로 목록을 줄이고, 시·도마다 보호 중인 아이 수를 보입니다.
 * 아이가 없는 시·도는 고른 상태가 아니면 흐리게 둡니다. 값은 검색 API·챗봇과 같은 짧은 이름(예: 충남, 전남·광주)입니다. '전남광주'·'광주'로도 찾습니다.
 */
export function SidoSelect({ species, value, onChange }: {
  species: SearchSpecies
  value: string[]
  onChange: (value: string[]) => void
}) {
  const catalogs = useRegionCatalogs()
  const [text, setText] = useState('')
  const list = catalogs?.[species].regions ?? []
  const word = text.replace(/[\s·]/g, '')
  const toggle = (name: string) => onChange(value.includes(name) ? value.filter(v => v !== name) : [...value, name])

  return <div className="breed-select">
    <div className="option-buttons"><button type="button" className={value.length ? '' : 'selected'} onClick={() => onChange([])}>전국{!value.length && <Icon name="check" size={13} />}</button></div>
    {list.length > 0 && <>
      <input className="breed-search" value={text} onChange={e => setText(e.target.value)} placeholder="시·도 이름으로 찾기" aria-label="시·도 이름으로 찾기" />
      <div className="breed-lists option-buttons">{list.filter(r => !word || r.name.replace('·', '').includes(word)).map(r => {
        const on = value.includes(r.name)
        return <button key={r.name} type="button" className={on ? 'selected' : ''} disabled={!on && r.count === 0} aria-pressed={on}
          onClick={() => toggle(r.name)}>{r.name}<small>{r.count}</small>{on && <Icon name="check" size={13} />}</button>
      })}</div>
    </>}
  </div>
}
