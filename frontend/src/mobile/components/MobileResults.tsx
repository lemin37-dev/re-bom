'use client'

import { Fragment } from 'react'
import { Icon } from '@/components/icons/Icon'
import { SearchPlaceMap } from '@/screens/common/SearchPlaceMap'
import { MascotState } from '@/components/mascot/MascotState'
import { RankOrderNote } from '@/components/search/RankOrderNote'
import { filterKeys, filterLabels, filterText, sortOptions } from '@/data/filters'
import { useExperience } from '@/providers/ExperienceProvider'
import { useSearch } from '@/providers/SearchProvider'
import type { SortOption } from '@/types/filters'
import { MobilePetCard } from './MobilePetCard'

/** 앱 검색 결과: 제목·지도 전환 → 정렬 → 적용 조건 → (지도) → 세로 카드 목록 */
export function MobileResults() {
  const { visible, total, hasMore, searched, searching, finding, loadingMore, error, retry, sort, setSort, availableFirst, toggleAvailableFirst, map, toggleMap, filters, species, openFilters, loadMore, resetAndSearch, matched, main, rankDebug } = useSearch()
  const { openAnimal } = useExperience()
  // 지도 보기에서는 첫 한 마리만 카드로 보여 줍니다.
  const cards = map ? visible.slice(0, 1) : visible

  return <section className="mobile-results" aria-live="polite">
    <div className="mobile-results-heading"><div>{finding
      // 찾는 동안에는 이전 결과의 마릿수를 보여 주지 않습니다(12-07)
      ? <><span className="eyebrow">문장과 조건을 함께 살펴보는 중이에요</span><h2>딱 맞는 친구를 찾고 있어요</h2></>
      : <><span className="eyebrow">{searched ? '조건에 맞는 공고를 찾았어요' : '작은 관심이 새로운 시작으로'}</span><h2>{searched ? '나와 맞는 친구' : '기다리고 있는 친구'} {!searching && <span>{total}</span>}</h2></>}</div><button onClick={toggleMap} className={`mobile-map-toggle ${map ? 'active' : ''}`}><Icon name={map ? 'grid' : 'pin'} size={17} />{map ? '목록' : '지도'}</button></div>
    <div className="mobile-result-tools"><button className={availableFirst ? 'on' : ''} onClick={toggleAvailableFirst} aria-pressed={availableFirst}><span className="checkbox">{availableFirst && <Icon name="check" size={12} />}</span>입양 가능 먼저</button><label><span className="sr-only">결과 정렬</span><select value={sort} onChange={e => setSort(e.target.value as SortOption)}>{sortOptions.map(option => <option key={option}>{option}</option>)}</select></label></div>
    {!searching && matched !== null && <p className="tag-match-note">고른 태그가 모두 맞는 아이 <b>{matched}마리</b>를 먼저 보여 드려요. 나머지 아이도 그 뒤에 이어져요.</p>}
    {!searching && main !== null && <p className="tier-note">아주 비슷한 아이 <b>{main}마리</b>를 먼저 보여 드려요.{total > main && <> 그 뒤 {total - main}마리는 조금 덜 비슷한 아이예요.</>}</p>}
    <RankOrderNote debug={rankDebug} />
    {searched && <div className="mobile-applied-filters">{filterKeys[species].map(key => <button key={key} onClick={openFilters}><span>{filterLabels[key]}</span>{filterText(key, filters)}</button>)}</div>}
    {!searching && !error && map && visible.length > 0 && <div className="mobile-search-map">
      <SearchPlaceMap onOpen={openAnimal} compact />
    </div>}
    {searching
      ? <MascotState kind="loading" />
      : error
        ? <MascotState kind="error" detail={error} serverHint={error.includes('연결')}><button className="primary-button" onClick={retry}>다시 불러오기</button></MascotState>
        : !visible.length
          ? searched ? <MascotState kind="no-results"><button className="primary-button" onClick={resetAndSearch}>조건 넓혀서 다시 찾기</button></MascotState> : <MascotState kind="empty" />
          : <div className="mobile-pet-list">{cards.map((a, i) => <Fragment key={a.id}>
              {!map && !availableFirst && main !== null && i === main && i > 0 && <p className="tier-divider">여기부터는 조금 덜 비슷한 아이예요</p>}
              <MobilePetCard animal={a} onOpen={openAnimal} featured={i === 0 && !map} />
            </Fragment>)}</div>}
    {!searching && !error && !map && hasMore && <button className="mobile-load-more" onClick={loadMore} disabled={loadingMore}>{loadingMore ? '불러오는 중' : '다른 친구도 만나기'}<span>{visible.length} / {total}</span><Icon name="plus" size={17} /></button>}
    <p className="mobile-data-note">공공데이터 구조동물 샘플 · 2026-10-30 기준<br />문장은 공고 글과, 첨부한 사진은 공고 사진과 닮은 순서로 앞에 보여 줘요.</p>
  </section>
}
