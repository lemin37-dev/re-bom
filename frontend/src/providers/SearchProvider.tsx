'use client'

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { allFilters, filtersFor, FIRST_PAGE_SIZE, initialFilters, initialSpecies, PAGE_SIZE } from '@/data/filters'
import { isAvailable } from '@/lib/animal'
import { ApiError, fetchAnimals, fetchQueryRewrite, type AnimalSearchParams } from '@/lib/api'
import { applyRewrite, availableFirstOrder, filtersToParams, sortToParam, toRewriteConditions, type SearchConditions } from '@/lib/search'
import type { Animal } from '@/types/animal'
import type { PageDebug } from '@/types/rank'
import type { FilterKey, Filters, SearchSpecies, SortOption } from '@/types/filters'
import type { RewriteConditions } from '@/types/rewrite'

/** 보호센터 조건: 등록번호로 찾고, 이름은 화면 표시용 */
export type CenterFilter = { regNo: string; name: string }

type SearchState = {
  query: string
  setQuery: (value: string) => void
  /** 첨부 사진 미리보기 blob URL. 검색하면 사진 벡터로 줄 세움(문장보다 우선) */
  photo: string | null
  /** 사진이 붙어 있으면 생김새(품종·털색·털·귀·눈매)는 사진이 대신 봄: 조건 창·태그에서 고를 수 없고 보내지 않음 */
  photoCovers: boolean
  setPhoto: (file: File | null) => void
  filters: Filters
  setFilters: (value: Filters) => void
  /** 고른 사진 태그 코드. 누르면 바로 다시 검색합니다 (문장은 입력 중인 것이 아니라 마지막으로 제출한 것만 씀). */
  tags: string[]
  /** 검색 탭 (강아지·고양이). 목록·조건·태그 세트가 모두 이 탭을 따릅니다. */
  species: SearchSpecies
  /** 탭 바꾸기. 그 탭에 없는 조건과 다른 종의 태그는 지웁니다. */
  chooseSpecies: (species: SearchSpecies) => void
  /** 태그 고르기·빼기 */
  toggleTag: (code: string) => void
  clearTags: () => void
  sort: SortOption
  setSort: (value: SortOption) => void
  availableFirst: boolean
  toggleAvailableFirst: () => void
  map: boolean
  toggleMap: () => void
  searched: boolean
  setSearched: (value: boolean) => void
  /** 첫 페이지를 불러오는 중 */
  searching: boolean
  /** 검색 버튼을 눌러 결과를 기다리는 중(문장을 조건으로 나누는 단계 포함). 결과 제목을 '찾고 있어요'로 바꿀 때 씁니다 */
  finding: boolean
  /** 다음 페이지를 불러오는 중 */
  loadingMore: boolean
  /** 서버 연결 실패 등 오류 문구 */
  error: string | null
  retry: () => void
  centerFilter: CenterFilter | null
  /** 지금 목록을 부른 조건과 사진 (지도가 같은 조건으로 부름) */
  listParams: AnimalSearchParams
  listPhoto: File | null
  /** 지금까지 불러온 동물 */
  visible: Animal[]
  /** 조건에 맞는 전체 수 */
  total: number
  /** 태그로 검색했을 때 고른 범주가 모두 맞는 아이 수 (목록 맨 앞). 태그 없이 검색하면 null */
  matched: number | null
  /** 문장으로 찾았을 때 기본 노출 수(이 뒤는 조금 덜 비슷한 '더보기' 구간). 문장 없이 찾으면 null */
  main: number | null
  /** API 를 REBOM_ENV=dev 로 띄웠을 때만: 정렬 순서 설명. prod 에서는 null */
  rankDebug: PageDebug | null
  hasMore: boolean
  loadMore: () => void
  /** 검색 실행. text·nextFilters·nextTags를 넘기면 검색어·조건·태그도 함께 바꿉니다. */
  search: (text?: string, nextFilters?: Filters, nextTags?: string[]) => void
  /** 조건을 모두 풀고 다시 검색 */
  resetAndSearch: () => void
  /** 조건이 하나라도 '무관'이 아님 (검색 영역의 '조건 초기화' 버튼을 보일지) */
  filtersChanged: boolean
  /** 지금 목록에 실제로 반영된 검색 수단(찾아보기·조건 적용 후). 입력만 하고 찾기 전에는 false (12-08) */
  appliedSources: { sentence: boolean; photo: boolean; filters: boolean; tags: boolean }
  /** 조건만 처음으로 되돌리고 바로 다시 찾음. 문장·사진·태그·탭은 그대로 */
  resetFilters: () => void
  /** 로고를 눌렀을 때: 새로고침(F5)과 같이 탭·문장·사진·조건·태그·정렬·보기를 모두 처음으로(12-08) */
  resetAll: () => void
  /** 검색창 전체 초기화(12-09): 지금 탭은 그대로, 문장·사진·조건·태그와 목록을 처음으로. 정렬·보기 방식은 유지 */
  resetSearch: () => void
  /** 검색창에 입력했거나 목록에 반영된 것이 하나라도 있는지 (전체 초기화 버튼 표시용) */
  searchDirty: boolean
  /** 특정 보호센터의 아이들만 보기 */
  focusCenter: (center: CenterFilter) => void
  /** 보호센터 조건 해제 (조건·검색 상태도 처음으로) */
  clearCenter: () => void
  setCenterFilter: (center: CenterFilter | null) => void
  /** 챗봇이 돌려준 조건(누적 전체)과 남은 문장으로 목록을 다시 찾음 */
  applyChat: (conditions: RewriteConditions, restText: string) => void
  /** 지금 왼쪽 목록에 적용된 조건·문장. 챗봇이 매 요청에 보내 직전 조건으로 쓴다(사람이 고른 필터를 이어받음) */
  chatContext: () => { conditions: RewriteConditions; restText: string }
  /** 조건 선택 창 */
  filterOpen: boolean
  /** 조건 창 열기. key 를 주면 그 조건 줄로 바로 이동합니다(12-08) */
  openFilters: (key?: FilterKey) => void
  /** 조건 창을 열 때 바로 보여 줄 조건 줄 */
  filterFocus: FilterKey | null
  closeFilters: () => void
  applyFilters: (value: Filters) => void
}

const SearchContext = createContext<SearchState | null>(null)

/** 입양 찾기 검색 상태. 웹/앱 모드를 오가도 같은 상태가 유지되도록 최상위에 둡니다. */
export function SearchProvider({ children }: { children: ReactNode }) {
  const [query, setQuery] = useState('')
  const [searched, setSearched] = useState(false)
  const [photoFile, setPhotoFile] = useState<File | null>(null)
  const photo = useMemo(() => (photoFile ? URL.createObjectURL(photoFile) : null), [photoFile])
  const [species, setSpecies] = useState<SearchSpecies>(initialSpecies)
  const [filters, setFilters] = useState<Filters>(initialFilters)
  const [tags, setTags] = useState<string[]>([])
  const [filterOpen, setFilterOpen] = useState(false)
  const [filterFocus, setFilterFocus] = useState<FilterKey | null>(null)
  const [sort, setSort] = useState<SortOption>('최신 공고 순')
  const [availableFirst, setAvailableFirst] = useState(false)
  const [map, setMap] = useState(false)
  const [centerFilter, setCenterFilter] = useState<CenterFilter | null>(null)
  // 검색 버튼을 누른 시점의 검색어·조건 (입력 중인 값과 구분)
  // exclude: 문장에서 뽑은 '원하지 않는 것'(Query Rewrite). 문장 검색 순위를 내린다
  const [submitted, setSubmitted] = useState<{ query: string; filters: Filters; tags: string[]; exclude: string[]; photo: File | null; seq: number }>({ query: '', filters: initialFilters, tags: [], exclude: [], photo: null, seq: 0 })

  // 불러온 결과는 어떤 조건(key)으로 받았는지와 함께 둡니다. key가 지금 조건과 다르면 '불러오는 중'입니다.
  type Result = { key: string; items: Animal[]; total: number; matched: number | null; main: number | null; debug: PageDebug | null; page: number; error: string | null }
  const [result, setResult] = useState<Result>({ key: '', items: [], total: 0, matched: null, main: null, debug: null, page: 0, error: null })
  const [retrySeq, setRetrySeq] = useState(0)
  const [loadingMore, setLoadingMore] = useState(false)
  const moreAbort = useRef<AbortController | null>(null)

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo) }, [photo])

  // 보호 중인 아이만 보여 줍니다. 검색 전에는 탭의 최신 공고, 검색 후에는 검색어·조건을 적용합니다.
  // 보호센터 보기는 그 센터의 모든 아이를 보여 주려고 탭을 따지지 않습니다.
  const params = useMemo<AnimalSearchParams>(() => ({
    state: 'protect',
    sort: sortToParam(sort),
    size: FIRST_PAGE_SIZE,
    ...(centerFilter ? { shelter: centerFilter.regNo } : searched
      ? { ...filtersToParams(species, submitted.filters, !!submitted.photo), q: submitted.query, tags: submitted.photo ? [] : submitted.tags, exclude: submitted.exclude }
      : { species }),
  }), [sort, centerFilter, searched, submitted, species])
  const searchPhoto = !centerFilter && searched ? submitted.photo : null
  const key = `${JSON.stringify(params)}#${submitted.seq}#${retrySeq}#${searchPhoto ? 'photo' : ''}`
  // 문장을 조건으로 나누는 중(Query Rewrite)도 '찾는 중'으로 보입니다.
  const [rewriting, setRewriting] = useState(false)
  const rewriteSeq = useRef(0)
  const searching = result.key !== key || rewriting

  useEffect(() => {
    const controller = new AbortController()
    moreAbort.current?.abort()
    fetchAnimals({ ...params, page: 1 }, controller.signal, searchPhoto)
      .then(res => setResult({ key, items: res.items, total: res.total, matched: res.matched, main: res.main, debug: res.debug, page: 1, error: null }))
      .catch(e => { if (!controller.signal.aborted) setResult({ key, items: [], total: 0, matched: null, main: null, debug: null, page: 0, error: e instanceof ApiError ? e.message : '목록을 불러오지 못했어요.' }) })
    return () => controller.abort()
  }, [params, key, searchPhoto])

  const loadMore = useCallback(() => {
    if (loadingMore || searching) return
    const controller = new AbortController()
    moreAbort.current = controller
    setLoadingMore(true)
    // 첫 화면 20건 뒤로는 불러온 수부터 8건씩
    fetchAnimals({ ...params, page: undefined, offset: result.items.length, size: PAGE_SIZE }, controller.signal, searchPhoto)
      .then(res => setResult(prev => prev.key !== key ? prev : { ...prev, items: [...prev.items, ...res.items.filter(a => !prev.items.some(p => p.id === a.id))], total: res.total, page: prev.page + 1 }))
      .catch(e => { if (!controller.signal.aborted) setResult(prev => ({ ...prev, error: e instanceof ApiError ? e.message : '목록을 더 불러오지 못했어요.' })) })
      .finally(() => setLoadingMore(false))
  }, [loadingMore, searching, params, result.items.length, key, searchPhoto])

  const items = result.items
  const total = result.total
  const error = searching ? null : result.error
  const visible = useMemo(() => availableFirst ? availableFirstOrder(items, isAvailable) : items, [items, availableFirst])

  function submit(next: SearchConditions, sentence: string, exclude: string[], photo: File | null) {
    setSpecies(next.species)
    setFilters(next.filters)
    setTags(next.tags)
    setSubmitted(prev => ({ query: sentence, filters: next.filters, tags: next.tags, exclude, photo, seq: prev.seq + 1 }))
    setSearched(true)
  }

  /**
   * 검색 실행. 문장이 있으면 먼저 조건과 남은 문장으로 나눠(Query Rewrite) 뽑힌 조건을 탭·조건 칩·태그에 넣고, 남은 문장으로 찾습니다.
   * 나누지 못하면(키 없음·실패) 원문 그대로 찾습니다. 입력칸의 문장은 바꾸지 않습니다.
   */
  function search(text?: string, nextFilters?: Filters, nextTags?: string[]) {
    setCenterFilter(null)
    const q = text !== undefined ? text : query
    if (text !== undefined) setQuery(text)
    const base: SearchConditions = { species, filters: nextFilters ?? filters, tags: nextTags ?? tags }
    const photo = photoFile
    const seq = ++rewriteSeq.current
    if (!q.trim()) { setRewriting(false); submit(base, q, [], photo); return }
    setRewriting(true)
    fetchQueryRewrite(q, species)
      .then(rw => rw.source === 'model'
        ? { next: applyRewrite(rw, base, !!photo), sentence: rw.restText, exclude: rw.conditions.exclude ?? [] }
        : { next: base, sentence: q, exclude: [] as string[] })
      .catch(() => ({ next: base, sentence: q, exclude: [] as string[] }))
      .then(({ next, sentence, exclude }) => {
        if (seq !== rewriteSeq.current) return // 그사이 다시 검색했으면 버림
        setRewriting(false)
        submit(next, sentence, exclude, photo)
      })
  }

  /**
   * 챗봇 조건을 왼쪽 목록에 적용(11절 결정 3). 챗봇 conditions 는 누적된 전체 조건이라 지금 조건 위에 덮지 않고
   * 처음 조건에서 시작합니다. 문장 검색과 같은 applyRewrite·submit 경로를 씁니다. 입력칸의 문장은 바꾸지 않습니다.
   */
  function applyChat(conditions: RewriteConditions, restText: string) {
    cancelRewrite()
    setCenterFilter(null)
    const start = conditions.species ?? species
    const base: SearchConditions = { species: start, filters: filtersFor(start, allFilters), tags: [] }
    submit(applyRewrite({ conditions }, base, !!photoFile), restText, conditions.exclude ?? [], photoFile)
  }

  function chatContext() {
    const applied = searched && !centerFilter
    const current: SearchConditions = applied ? { species, filters: submitted.filters, tags: submitted.tags } : { species, filters: filtersFor(species, allFilters), tags: [] }
    return { conditions: toRewriteConditions(current, applied ? submitted.exclude : [], applied && !!submitted.photo), restText: applied ? submitted.query : '' }
  }

  // 태그·조건은 고르는 즉시 검색합니다(검색 전이어도). 아직 제출하지 않은 입력 문장이 섞이지 않게 마지막 제출 문장·사진을 그대로 씁니다.
  function cancelRewrite() { rewriteSeq.current++; setRewriting(false) }

  function refine(nextTags: string[], nextFilters: Filters = filters) {
    cancelRewrite()
    setCenterFilter(null)
    setTags(nextTags)
    setFilters(nextFilters)
    setSubmitted(prev => ({ ...prev, filters: nextFilters, tags: nextTags, seq: prev.seq + 1 }))
    setSearched(true)
  }

  /** 강아지·고양이를 바꾸면 문장·사진·조건·태그를 모두 처음으로 되돌리고, 그 탭의 최신 공고를 보여 줍니다(12-07 결정) */
  /** 문장·사진·조건·태그와 목록을 처음으로 (탭 전환·전체 초기화 공통) */
  function clearSearch() {
    cancelRewrite()
    setCenterFilter(null)
    setQuery('')
    setPhotoFile(null)
    setFilters(allFilters)
    setTags([])
    setSubmitted(prev => ({ query: '', filters: allFilters, tags: [], exclude: [], photo: null, seq: prev.seq + 1 }))
    setSearched(false)
  }

  function chooseSpecies(next: SearchSpecies) {
    if (next === species) return
    setSpecies(next)
    clearSearch()
  }

  const value: SearchState = {
    query, setQuery, photo, photoCovers: photoFile !== null, setPhoto: setPhotoFile, filters, setFilters, sort, setSort,
    tags,
    species, chooseSpecies,
    toggleTag: code => refine(tags.includes(code) ? tags.filter(t => t !== code) : [...tags, code]),
    clearTags: () => refine([]),
    availableFirst, toggleAvailableFirst: () => setAvailableFirst(v => !v),
    map, toggleMap: () => setMap(v => !v),
    searched, setSearched, searching, finding: rewriting || (searching && searched), loadingMore, error,
    retry: () => setRetrySeq(n => n + 1),
    centerFilter, listParams: params, listPhoto: searchPhoto, visible, total, matched: searching ? null : result.matched, main: searching ? null : result.main, rankDebug: searching ? null : result.debug, hasMore: items.length < total, loadMore,
    search,
    applyChat,
    chatContext,
    resetAndSearch: () => search('', allFilters, []),
    filtersChanged: JSON.stringify(filters) !== JSON.stringify(allFilters),
    appliedSources: {
      sentence: !!params.q?.trim(),
      photo: !!searchPhoto,
      filters: searched && !centerFilter && JSON.stringify(submitted.filters) !== JSON.stringify(allFilters),
      tags: (params.tags?.length ?? 0) > 0,
    },
    resetFilters: () => refine(tags, allFilters),
    resetSearch: clearSearch,
    searchDirty: !!query.trim() || photoFile !== null || tags.length > 0 || centerFilter !== null
      || JSON.stringify(filters) !== JSON.stringify(allFilters) || searched,
    resetAll: () => {
      cancelRewrite(); setCenterFilter(null)
      setSpecies(initialSpecies); setQuery(''); setPhotoFile(null); setFilters(initialFilters); setTags([])
      setSort('최신 공고 순'); setAvailableFirst(false); setMap(false)
      setSubmitted(prev => ({ query: '', filters: initialFilters, tags: [], exclude: [], photo: null, seq: prev.seq + 1 }))
      setSearched(false)
    },
    focusCenter: center => { cancelRewrite(); setCenterFilter(center); setFilters(allFilters); setTags([]); setQuery(''); setSubmitted(prev => ({ ...prev, query: '' })); setSearched(true); setMap(false) },
    clearCenter: () => { setCenterFilter(null); setFilters(initialFilters); setTags([]); setSearched(false) },
    setCenterFilter,
    filterOpen,
    openFilters: key => { setFilterFocus(key ?? null); setFilterOpen(true) },
    filterFocus,
    closeFilters: () => setFilterOpen(false),
    applyFilters: next => { setFilterOpen(false); refine(tags, next) },
  }
  return <SearchContext.Provider value={value}>{children}</SearchContext.Provider>
}

export function useSearch() {
  const context = useContext(SearchContext)
  if (!context) throw new Error('useSearch는 SearchProvider 안에서만 사용할 수 있어요.')
  return context
}
