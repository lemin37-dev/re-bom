'use client'

import { PetCard } from '@/components/animal/PetCard'
import { Icon } from '@/components/icons/Icon'
import { MascotState } from '@/components/mascot/MascotState'
import { RankOrderNote } from '@/components/search/RankOrderNote'
import { ResultNote } from '@/components/search/ResultNote'
import { StatusLegend } from '@/components/search/StatusLegend'
import { sortOptions } from '@/data/filters'
import { useExperience } from '@/providers/ExperienceProvider'
import { useSearch } from '@/providers/SearchProvider'
import type { SortOption } from '@/types/filters'
import { ResultMap } from './ResultMap'

/** 웹 검색 결과: 제목·정렬 도구 + 카드 그리드 또는 지도 */
export function SearchResults() {
  const { visible, total, hasMore, searched, searching, finding, loadingMore, error, retry, sort, setSort, availableFirst, toggleAvailableFirst, map, toggleMap, loadMore, resetAndSearch, main, rankDebug, appliedSources: applied, centerFilter, matched } = useSearch()
  // 무엇으로 찾았는지: 제목 아래 한 줄 (예: 문장·생활 조건에 맞는 공고예요)
  const used = [applied.sentence && '문장', applied.photo && '사진', applied.filters && '생활 조건', applied.tags && '태그'].filter(Boolean).join('·')
  const { openAnimal } = useExperience()

  return <section className="results" aria-live="polite">
    <div className="results-heading">
      <div className="results-title">{finding
        // 찾는 동안에는 이전 결과의 마릿수를 보여 주지 않습니다(12-07)
        ? <><h2>딱 맞는 친구를 찾고 있어요</h2><span>문장과 조건을 함께 살펴보는 중이에요</span></>
        : searching ? <><h2>새로운 인연을 기다리는 친구들</h2><span>작은 관심이, 한 아이의 봄이 될 수 있어요</span></>
        : <><h2>{searched ? <>검색 결과 <em>{total}</em>마리</> : <>새로운 인연을 기다리는 친구들 <em>{total}</em></>}{/* 태그로 찾았을 때 태그 정보가 없는 아이도 남으므로, 고른 태그에 모두 맞는 수를 함께(12-08) */}{applied.tags && matched !== null && matched < total && <small className="results-matched">고른 태그에 모두 맞는 아이 {matched}마리</small>}</h2><span>{!searched ? '작은 관심이, 한 아이의 봄이 될 수 있어요' : centerFilter ? `${centerFilter.name}에서 기다리는 아이들이에요` : used ? `${used}에 맞는 공고예요` : '보호 중인 모든 공고예요'}</span></>}</div>
      <div className="result-tools">
        <button className={`available-toggle ${availableFirst ? 'on' : ''}`} onClick={toggleAvailableFirst} aria-pressed={availableFirst}><span className="checkbox">{availableFirst && <Icon name="check" size={12} />}</span>입양 가능 먼저</button>
        {/* 문장·사진으로 찾으면 추천순(비슷한 순)만 쓰고 정렬 상자를 숨김 (front_notice_filter_spec 5.2, 11-19 결정) */}
        {!applied.sentence && !applied.photo && <select value={sort} onChange={e => setSort(e.target.value as SortOption)} aria-label="결과 정렬">{sortOptions.map(option => <option key={option}>{option}</option>)}</select>}
        <button className={`view-button ${map ? 'on' : ''}`} onClick={toggleMap}><Icon name={map ? 'grid' : 'pin'} size={15} />{map ? '목록으로 보기' : '지도로 보기'}</button>
      </div>
    </div>
    {/* 결과 안내는 한 줄로(12-08): 문장·사진·태그에 맞는 말만 */}
    <ResultNote />
    {/* 지도 보기에는 카드가 없어 상태 설명을 두지 않습니다(12-08) */}
    {!map && <StatusLegend />}
    <RankOrderNote debug={rankDebug} />
    {searching
      ? <MascotState kind="loading" />
      : error
        ? <MascotState kind="error" detail={error} serverHint={error.includes('연결')}><button className="primary-button" onClick={retry}>다시 불러오기</button></MascotState>
        : !visible.length
          ? searched ? <MascotState kind="no-results"><button className="primary-button" onClick={resetAndSearch}>조건 넓혀서 다시 찾기</button></MascotState> : <MascotState kind="empty" />
          : map
            ? <ResultMap onOpen={openAnimal} />
            // 기본 노출과 더보기의 경계는 구분선 대신 카드에 표시합니다(12-08). 구분선은 그리드 줄을 중간에 끊어
            // 4칸이 다 차지 않은 줄이 생겼습니다. '입양 가능 먼저'로 순서를 바꾸면 경계가 의미 없어 표시하지 않습니다
            : <div className="animal-grid">{visible.map((a, i) =>
              <PetCard key={a.id} animal={a} onOpen={openAnimal} lessSimilar={!availableFirst && main !== null && main > 0 && i >= main} />)}</div>}
    {!searching && !error && !map && hasMore && <button className="load-more" onClick={loadMore} disabled={loadingMore}>{loadingMore ? '불러오는 중' : '기다리는 친구 더 만나기'} <span>{visible.length} / {total}</span><Icon name="plus" size={15} /></button>}
  </section>
}
