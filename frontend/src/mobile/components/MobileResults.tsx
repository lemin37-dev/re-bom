'use client'

import { Fragment } from 'react'
import { Icon } from '@/components/icons/Icon'
import { SearchPlaceMap } from '@/screens/common/SearchPlaceMap'
import { MascotState } from '@/components/mascot/MascotState'
import { RankOrderNote } from '@/components/search/RankOrderNote'
import { ResultNote } from '@/components/search/ResultNote'
import { StatusLegend } from '@/components/search/StatusLegend'
import { filterKeys, filterLabels, filterText, sortOptions } from '@/data/filters'
import { useExperience } from '@/providers/ExperienceProvider'
import { useSearch } from '@/providers/SearchProvider'
import type { SortOption } from '@/types/filters'
import { MobilePetCard } from './MobilePetCard'

/** 앱 검색 결과: 제목·지도 전환 → 정렬 → 적용 조건 → (지도) → 세로 카드 목록 */
export function MobileResults() {
  const { visible, total, hasMore, searched, searching, finding, loadingMore, error, retry, sort, setSort, availableFirst, toggleAvailableFirst, map, toggleMap, filters, species, openFilters, loadMore, resetAndSearch, main, rankDebug, matched, appliedSources: applied } = useSearch()
  const { openAnimal } = useExperience()
  // 지도 보기에서는 첫 한 마리만 카드로 보여 줍니다.
  const cards = map ? visible.slice(0, 1) : visible

  return <section className="mobile-results" aria-live="polite">
    <div className="mobile-results-heading"><div>{finding
      // 찾는 동안에는 이전 결과의 마릿수를 보여 주지 않습니다(12-07)
      ? <><span className="eyebrow">문장과 조건을 함께 살펴보는 중이에요</span><h2>딱 맞는 친구를 찾고 있어요</h2></>
      : <><span className="eyebrow">{searched ? '조건에 맞는 공고를 찾았어요' : '작은 관심이 새로운 시작으로'}</span><h2>{searched ? '나와 맞는 친구' : '기다리고 있는 친구'} {!searching && <span>{total}</span>}</h2>{!finding && applied.tags && matched !== null && matched < total && <p className="mobile-results-matched">고른 태그에 모두 맞는 아이 {matched}마리</p>}</>}</div><button onClick={toggleMap} className={`mobile-map-toggle ${map ? 'active' : ''}`}><Icon name={map ? 'grid' : 'pin'} size={17} />{map ? '목록' : '지도'}</button></div>
    <div className="mobile-result-tools"><button className={availableFirst ? 'on' : ''} onClick={toggleAvailableFirst} aria-pressed={availableFirst}><span className="checkbox">{availableFirst && <Icon name="check" size={12} />}</span>입양 가능 먼저</button>{/* 문장·사진 검색은 추천순만 (front_notice_filter_spec 5.2) */}{!applied.sentence && !applied.photo && <label><span className="sr-only">결과 정렬</span><select value={sort} onChange={e => setSort(e.target.value as SortOption)}>{sortOptions.map(option => <option key={option}>{option}</option>)}</select></label>}</div>
    {/* 결과 안내는 한 줄로(12-08) */}
    <ResultNote />
    {/* 지도 보기에는 카드가 없어 상태 설명을 두지 않습니다(12-08) */}
    {!map && <StatusLegend />}
    <RankOrderNote debug={rankDebug} />
    {searched && <div className="mobile-applied-filters">{filterKeys[species].map(key => <button key={key} onClick={() => openFilters(key)}><span>{filterLabels[key]}</span>{filterText(key, filters)}</button>)}</div>}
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
  </section>
}
