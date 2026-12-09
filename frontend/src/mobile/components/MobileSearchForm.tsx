'use client'

import { useRef } from 'react'
import { Icon } from '@/components/icons/Icon'
import { SpeciesTabs } from '@/components/search/SpeciesTabs'
import { TagPicker } from '@/components/search/TagPicker'
import { filterKeys, filterLabels, filterText, searchPlaceholders } from '@/data/filters'
import { useSearch } from '@/providers/SearchProvider'

/** 앱 검색 박스: 강아지·고양이 탭 · 여러 줄 문장 입력 · 사진 첨부 · 생활 조건 요약 · 사진 태그 */
export function MobileSearchForm() {
  const { query, setQuery, photo, setPhoto, filters, species, openFilters, search, searching, filtersChanged, resetFilters, appliedSources: used } = useSearch()
  const file = useRef<HTMLInputElement>(null)
  const pickPhoto = () => file.current?.click()

  return <form className="mobile-search-box" onSubmit={e => { e.preventDefault(); search() }}>
    <SpeciesTabs compact />
    <label className="mobile-query-label" htmlFor="mobile-query">어떤 친구와 함께하고 싶나요?</label>
    <div className="mobile-query"><Icon name="search" size={21} /><textarea id="mobile-query" value={query} onChange={e => setQuery(e.target.value)} rows={2} placeholder={searchPlaceholders[species].app} /></div>
    <div className="mobile-attachments">
      {photo
        ? <div className="mobile-photo-chip">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <button type="button" onClick={pickPhoto} aria-label="첨부 사진 바꾸기"><span className="mobile-photo-thumb"><img src={photo} alt="첨부한 동물 사진" /></span><span><b>사진 1장</b>닮은 친구도 함께 찾아요</span></button>
            <button type="button" onClick={() => setPhoto(null)} aria-label="첨부 사진 삭제"><Icon name="close" size={16} /></button>
          </div>
        : <button className="mobile-add-photo" type="button" onClick={pickPhoto}><Icon name="image" />사진으로도 찾기<Icon name="plus" size={15} /></button>}
      <input ref={file} type="file" accept="image/*" className="hidden-input" onChange={e => { const selected = e.target.files?.[0]; if (selected) setPhoto(selected); e.target.value = '' }} />
    </div>
    <div className="mobile-condition-row"><button type="button" className="mobile-filter-trigger" onClick={() => openFilters()}><Icon name="grid" size={16} />생활 조건<span>{filterKeys[species].length}</span><Icon name="plus" size={14} /></button>{filtersChanged && <button type="button" className="mobile-reset-filters" onClick={resetFilters}>초기화</button>}</div>
    {/* 조건마다 이름과 값을 칩으로(웹과 같게). 누르면 그 조건 줄로 바로 엽니다(12-08) */}
    <div className="mobile-condition-chips">{filterKeys[species].map(key => <button type="button" key={key} onClick={() => openFilters(key)}><span>{filterLabels[key]}</span>{filterText(key, filters)}</button>)}</div>
    <TagPicker compact />
    <button type="submit" className="peach-button mobile-search-submit" disabled={searching}><Icon name="search" size={19} />{searching ? '맞는 친구를 찾고 있어요' : '나와 맞는 친구 찾아보기'}<Icon name="arrow" size={18} /></button>
    {(used.sentence || used.photo || used.filters || used.tags) && <div className="mobile-source-caption">{used.sentence && <span className="source green">문장</span>}{used.photo && <span className="source peach">사진</span>}{used.filters && <span className="source sage">조건</span>}{used.tags && <span className="source sage">태그</span>}<span>한 번에 함께 살펴요</span></div>}
  </form>
}
