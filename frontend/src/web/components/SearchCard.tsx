'use client'

import { useRef } from 'react'
import { Icon } from '@/components/icons/Icon'
import { SpeciesTabs } from '@/components/search/SpeciesTabs'
import { TagPicker } from '@/components/search/TagPicker'
import { filterKeys, filterLabels, filterText, searchPlaceholders } from '@/data/filters'
import { useSearch } from '@/providers/SearchProvider'

/** 웹 검색 카드: 강아지·고양이 탭 · 문장 입력 · 사진 첨부 · 조건 칩 · 사진 태그 */
export function SearchCard() {
  const { query, setQuery, photo, setPhoto, filters, species, openFilters, search, searching, filtersChanged, resetFilters, resetSearch, searchDirty, appliedSources: used } = useSearch()
  const fileRef = useRef<HTMLInputElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const pickPhoto = () => fileRef.current?.click()

  return <section className="search-card" aria-label="입양 친구 검색">
    {/* 탭 줄 오른쪽(찾아보기 위): 검색창 전체 초기화. 입력했거나 목록에 반영된 것이 있을 때만(12-09) */}
    <div className="search-card-head"><SpeciesTabs />{searchDirty && <button type="button" className="reset-search" onClick={resetSearch}>검색 초기화</button>}</div>
    <form className="search-top" onSubmit={e => { e.preventDefault(); search() }}>
      <div className="sentence-input"><Icon name="search" size={23} /><input ref={inputRef} aria-label="찾고 싶은 친구를 문장으로 입력" value={query} onChange={e => setQuery(e.target.value)} placeholder={searchPlaceholders[species].web} />
        {/* 문장만 지우기(12-09). 목록은 찾아보기를 눌러야 바뀜 */}
        {query && <button type="button" className="clear-sentence" onClick={() => { setQuery(''); inputRef.current?.focus() }} aria-label="문장 지우기"><Icon name="close" size={15} /></button>}</div>
      {photo
        ? <div className="photo-chip">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <button className="photo-preview" type="button" onClick={pickPhoto} aria-label="첨부 사진 변경"><img src={photo} alt="첨부한 동물 사진" /></button>
            <button className="photo-copy" type="button" onClick={pickPhoto}><strong>사진 1장</strong><span>이 아이와 닮은 친구</span></button>
            <button type="button" className="icon-button" onClick={() => setPhoto(null)} aria-label="첨부 사진 삭제"><Icon name="close" size={16} /></button>
          </div>
        : <button type="button" className="photo-add" onClick={pickPhoto}><Icon name="image" />사진으로 찾기</button>}
      <input ref={fileRef} className="hidden-input" type="file" accept="image/*" onChange={e => { const file = e.target.files?.[0]; if (file) setPhoto(file); e.target.value = '' }} />
      <button className="search-button" type="submit" disabled={searching}><Icon name="search" size={20} />{searching ? '찾고 있어요' : '찾아보기'}</button>
    </form>
    <div className="search-bottom">
      <div className="filter-chips">
        {/* 전체 조건을 처음부터 보기(강조 없음). 칩은 그 조건 줄로 바로 엽니다(12-08) */}
        <button className="filter-open" onClick={() => openFilters()}><Icon name="grid" size={13} />조건 찾아보기</button>
        {filterKeys[species].map(key => <button key={key} className="filter-chip" onClick={() => openFilters(key)}><span>{filterLabels[key]}</span> {filterText(key, filters)}</button>)}
        {filtersChanged && <button className="reset-filters" onClick={resetFilters}><Icon name="close" size={12} />조건 초기화</button>}
      </div>
      {/* 찾아보기·조건 적용으로 목록에 실제 반영된 것만 표시(12-08) */}
      {(used.sentence || used.photo || used.filters || used.tags) && <div className="search-sources"><span>함께 검색 중</span>{used.sentence && <b className="source green"><i />문장</b>}{used.photo && <b className="source peach"><i />사진</b>}{used.filters && <b className="source sage"><i />조건</b>}{used.tags && <b className="source sage"><i />태그</b>}</div>}
    </div>
    <TagPicker />
  </section>
}
