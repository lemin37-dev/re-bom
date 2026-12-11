'use client'

import { useEffect, useRef, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { BreedSelect } from '@/components/search/BreedSelect'
import { SidoSelect } from '@/components/search/SidoSelect'
import { allFilters, COLOR_GROUPS, colorLabel, filterKeys, filterLabels, filterOptions } from '@/data/filters'
import { PHOTO_COVERED_FILTERS } from '@/lib/search'
import { useSearch } from '@/providers/SearchProvider'
import type { Filters } from '@/types/filters'

/** 생활 조건 선택 창. 웹은 가운데 모달, 앱은 바텀시트(sheet)로 표시됩니다. 적용 버튼 없이 닫아도(닫기·바깥 누르기·Esc) 고른 조건을 적용합니다. */
export function FilterDialog({ sheet }: { sheet: boolean }) {
  const { filters, species, filterOpen, filterFocus, closeFilters, applyFilters, photoCovers } = useSearch()
  // 사진으로 찾을 때 품종·털색은 사진이 대신 봅니다(12-01 결정). 그 칸은 고를 수 없고 보내지 않습니다
  const covered = (key: string) => photoCovers && (PHOTO_COVERED_FILTERS as readonly string[]).includes(key)
  const [draft, setDraft] = useState<Filters>(filters)
  const dialogRef = useRef<HTMLDialogElement>(null)
  // 창을 열 때의 조건으로 초안을 채웁니다.
  const [wasOpen, setWasOpen] = useState(filterOpen)
  if (filterOpen !== wasOpen) {
    setWasOpen(filterOpen)
    if (filterOpen) setDraft(filters)
  }
  useEffect(() => {
    if (!filterOpen) { dialogRef.current?.close(); return }
    dialogRef.current?.showModal()
    // 조건 칩을 눌러 열었으면 그 조건 줄을 맨 위로 바로 보여 줍니다(12-08)
    const target = filterFocus && dialogRef.current?.querySelector<HTMLElement>(`[data-filter="${filterFocus}"]`)
    const body = dialogRef.current?.querySelector<HTMLElement>('.dialog-body')
    if (body) body.scrollTop = target ? body.scrollTop + target.getBoundingClientRect().top - body.getBoundingClientRect().top : 0
  }, [filterOpen, filterFocus])
  // 바꾼 것이 없으면 다시 찾지 않고 닫기만 합니다.
  const leave = () => { if (JSON.stringify(draft) !== JSON.stringify(filters)) applyFilters(draft); else closeFilters() }

  return <dialog ref={dialogRef} className={`filter-dialog ${sheet ? 'app-filter-sheet' : ''}`} aria-label="생활 조건 선택" onCancel={e => { e.preventDefault(); leave() }} onClick={e => { if (e.target === dialogRef.current) leave() }}>
    <div className="dialog-header"><div><span className="eyebrow">나의 일상에 맞춰서</span><h2>어떤 친구를 찾고 있나요?</h2></div><button className="icon-button" onClick={leave} aria-label="조건 창 닫기"><Icon name="close" /></button></div>
    {/* 본문만 스크롤하고 버튼 줄은 항상 아래에 따로 둡니다. 조건이 버튼 뒤로 가려지지 않게(12-07) */}
    <div className="dialog-body">
    <p className="dialog-description">꼭 필요한 조건만 골라도 괜찮아요.</p>
    {filterKeys[species].map(key => <fieldset key={key} data-filter={key} className={filterFocus === key ? 'focused' : ''} disabled={covered(key)}><legend>{filterLabels[key]}{covered(key) && <span className="dialog-description"> · 사진으로 찾는 동안은 사진이 대신 봐요</span>}</legend>{key === 'breed'
      ? <BreedSelect species={species} breed={draft.breed} withSimilar={draft.withSimilar === 'Y'}
          onChange={(breed, withSimilar) => setDraft({ ...draft, breed, withSimilar: withSimilar ? 'Y' : '' })} />
      : key === 'region' ? <SidoSelect species={species} value={draft.region} onChange={region => setDraft({ ...draft, region })} />
      : key === 'color' ? <ColorSelect value={draft.color} onChange={color => setDraft({ ...draft, color })} />
      : <div className="option-buttons">{filterOptions[key].map(option => <button className={draft[key] === option ? 'selected' : ''} key={option} onClick={() => setDraft({ ...draft, [key]: option })}>{option}</button>)}</div>}</fieldset>)}
    </div>
    <div className="dialog-actions"><button className="reset-button" onClick={() => setDraft(allFilters)}>조건 초기화</button><button className="primary-button" onClick={() => applyFilters(draft)}>선택한 조건 적용<Icon name="check" size={17} /></button></div>
  </dialog>
}

/** 털색계열 여러 개 고르기. '무관'은 모두 지웁니다 */
function ColorSelect({ value, onChange }: { value: string[]; onChange: (value: string[]) => void }) {
  const button = (label: string, on: boolean, onClick: () => void) =>
    <button key={label} type="button" className={on ? 'selected' : ''} aria-pressed={on} onClick={onClick}>{label}</button>
  return <div className="option-buttons">
    {button('무관', !value.length, () => onChange([]))}
    {COLOR_GROUPS.map(g => button(colorLabel(g), value.includes(g), () => onChange(value.includes(g) ? value.filter(v => v !== g) : [...value, g])))}
  </div>
}
