'use client'

import { useEffect, useMemo, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { KoreaMap } from '@/components/map/KoreaMap'
import { MascotState } from '@/components/mascot/MascotState'
import { ApiError, fetchShelters } from '@/lib/api'
import { DEFAULT_BASE, distanceKm, distanceLabel, groupByPlace, placeId, placeMarker, type Point, readMyLocation, apiShelterPoint } from '@/lib/shelter-map'
import type { ShelterSummary } from '@/types/animal'

const LIST_STEP = 8
const ALL = '전체 지역'
const ALL_DISTRICT = '시·군·구 전체'

/** 보호센터 화면 (웹·앱 공통 본문). 앱(compact)에서는 목록/지도 전환 버튼을 추가로 보여 줍니다. */
export function ShelterDirectory({ onFind, compact = false }: { onFind: (center: ShelterSummary) => void; compact?: boolean }) {
  const [shelters, setShelters] = useState<ShelterSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)
  const [mapView, setMapView] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [region, setRegion] = useState(ALL)
  const [district, setDistrict] = useState(ALL_DISTRICT)
  const [limit, setLimit] = useState(LIST_STEP)
  const [selected, setSelected] = useState<string | null>(null)
  const [expandedPlace, setExpandedPlace] = useState<string[] | null>(null)
  const [me, setMe] = useState<(Point & { accuracy: number }) | null>(null)
  const [locating, setLocating] = useState<'idle' | 'busy' | 'denied'>('idle')
  const [focus, setFocus] = useState<{ lat: number; lng: number; zoom?: number } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchShelters(controller.signal)
      .then(list => { setShelters(list); setError(null) })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof ApiError ? e.message : '보호센터를 불러오지 못했어요.') })
    return () => controller.abort()
  }, [retry])

  const regionOptions = useMemo(() => [...new Set((shelters ?? []).map(s => s.sido).filter((s): s is string => !!s))].sort(), [shelters])
  const districtOptions = useMemo(() => region === ALL ? [] : [...new Set((shelters ?? []).filter(s => s.sido === region).map(s => s.sigungu).filter((s): s is string => !!s))].sort(), [shelters, region])
  // 가까운 순: 내 위치, 받지 못했으면 서울 강남구 기준 (위치를 모르는 보호센터는 맨 뒤)
  const [mapBase, setMapBase] = useState<Point | null>(null)
  const base = mapBase ?? me ?? DEFAULT_BASE
  const filtered = useMemo(() => {
    const inRegion = (shelters ?? []).filter(s => (region === ALL || s.sido === region) && (district === ALL_DISTRICT || s.sigungu === district))
    const normalize = (value: string) =>
      value.normalize('NFKC').toLowerCase().replace(/\s+/g, '')

    const tokens = keyword.trim().split(/\s+/).filter(Boolean).map(normalize)

    const matched = inRegion.filter(s => {
      const text = normalize(
        [s.name, s.addr, s.sido, s.sigungu].filter(Boolean).join(' ')
      )
      return tokens.every(token => text.includes(token))
    })

    const far = (s: ShelterSummary) => { const p = apiShelterPoint(s); return p ? distanceKm(base, p) : Infinity }
    return [...matched].sort((a, b) => far(a) - far(b))
  }, [shelters, region, district, base, keyword])

  const visibleLimit = limit
  const selectedShelter = filtered.find(s => s.regNo === selected)
  const selectedPoint = apiShelterPoint(selectedShelter)

  const prioritized = [...filtered].sort((a, b) => {
    const priority = (s: ShelterSummary) => {
      if (s.regNo === selected) return 0
      const p = apiShelterPoint(s)
      if (p && selectedPoint && placeId(p) === placeId(selectedPoint)) return 1
      return 2
    }
    return priority(a) - priority(b)
  })

  const list = prioritized.slice(0, visibleLimit)

  useEffect(() => {
    if (!selected) return

    const frame = requestAnimationFrame(() => {
      document.getElementById(`shelter-card-${selected}`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'nearest',
        inline: 'nearest',
      })
    })

    return () => cancelAnimationFrame(frame)
  }, [selected, visibleLimit])
  const current = filtered.find(s => s.regNo === selected)
  const currentPoint = apiShelterPoint(current)
  // 같은 건물에 시·군마다 따로 등록된 보호센터는 지도에서 점 하나로 묶음
  const { places } = useMemo(() => groupByPlace(filtered, s => s.regNo, apiShelterPoint), [filtered])
  const markers = useMemo(() => places.map(p => {
    const n = p.items.reduce((sum, s) => sum + s.animalCount, 0)
    return placeMarker(p.id, n, `${p.items[0].name} · 보호 중 ${n}마리${p.precision === 'region' ? ' (대략 위치)' : ''}`)
  }), [places])
  const currentPlace = currentPoint ? places.find(p => p.id === placeId(currentPoint)) : undefined
  const expandedShelters = expandedPlace
    ? places.filter(p => expandedPlace.includes(p.id)).flatMap(p => p.items)
    : []
  const away = (regNo: string) => { const p = apiShelterPoint(shelters?.find(s => s.regNo === regNo)); return p ? distanceLabel(distanceKm(base, p)) : null }
  const baseLabel = mapBase ? '지도 선택 위치' : me ? '내 위치' : DEFAULT_BASE.label

  async function locate() {
    setLocating('busy')
    try {
      const here = await readMyLocation()
      setMapBase(null); setMe(here); setSelected(null); setLimit(LIST_STEP); setFocus({ lat: here.lat, lng: here.lng, zoom: 13 }); setLocating('idle')
    } catch { setLocating('denied') }
  }

  /** 고른 보호센터들의 가운데로 지도를 옮김 (없으면 전국) */
  function focusOn(list: ShelterSummary[], zoom: number) {
    const pts = list.map(s => apiShelterPoint(s)).filter(p => p !== null)
    setFocus(!pts.length ? null : { lat: pts.reduce((n, p) => n + p.lat, 0) / pts.length, lng: pts.reduce((n, p) => n + p.lng, 0) / pts.length, zoom })
  }

  /** 시·도를 고르면 시·군·구 목록이 그 시·도의 것으로 바뀜 */
  function submitSearch() {
    const points = filtered.map(s => apiShelterPoint(s)).filter(p => p !== null)

    if (!points.length) return

    const south = Math.min(...points.map(p => p.lat))
    const north = Math.max(...points.map(p => p.lat))
    const west = Math.min(...points.map(p => p.lng))
    const east = Math.max(...points.map(p => p.lng))

    const span = Math.max(north - south, east - west)
    const zoom = points.length === 1 || span === 0
      ? 15
      : Math.max(7, Math.min(15, Math.floor(Math.log2(180 / span / 2))))

    setExpandedPlace(null)
    setSelected(points.length === 1 && filtered.length === 1 ? filtered[0].regNo : null)
    setFocus({
      lat: (south + north) / 2,
      lng: (west + east) / 2,
      zoom,
    })
  }

  function pickRegion(next: string) {
    setRegion(next); setDistrict(ALL_DISTRICT); setLimit(LIST_STEP); setSelected(null); setExpandedPlace(null)
    if (next === ALL) setFocus(null)
    else focusOn((shelters ?? []).filter(s => s.sido === next), /특별시|광역시/.test(next) ? 10.5 : 8.5)
  }

  function pickDistrict(next: string) {
    setDistrict(next); setLimit(LIST_STEP); setSelected(null); setExpandedPlace(null)
    focusOn((shelters ?? []).filter(s => s.sido === region && (next === ALL_DISTRICT || s.sigungu === next)), next === ALL_DISTRICT ? (/특별시|광역시/.test(region) ? 10.5 : 8.5) : 11)
  }

  /** 보호센터를 골라 지도를 그 위치로 */
  function choose(regNo: string | null) {
    setSelected(regNo)
    const p = apiShelterPoint(shelters?.find(s => s.regNo === regNo))
    if (p) setFocus({ lat: p.lat, lng: p.lng })
  }

  return <section className="directory-page" data-view={mapView ? 'map' : 'list'}>
    <div className="page-heading"><div><div className="eyebrow"><Icon name="pin" size={15} />새로운 인연이 시작되는 곳</div><h1>친구들이 머무는 보호센터</h1><p>보호센터를 찾고, 그곳에서 기다리는 아이들을 만나 보세요.</p></div></div>
    {error
      ? <MascotState kind="error" detail={error} serverHint={error.includes('연결')}><button className="primary-button" onClick={() => setRetry(n => n + 1)}>다시 불러오기</button></MascotState>
      : !shelters
        ? <MascotState kind="loading" />
        : <>
          <div className="directory-toolbar">
          <div className="directory-search">
            <span style={{ color: '#64748b' }} aria-hidden="true">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg>
            </span>
            <input
              type="search"
              onKeyDown={e => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault()
                  submitSearch()
                }
              }}
              value={keyword}
              onChange={e => {
                setKeyword(e.target.value)
                setSelected(null)
                setExpandedPlace(null)
                setLimit(LIST_STEP)
              }}
              placeholder={'\ubcf4\ud638\uc18c \uc774\ub984 \ub610\ub294 \uc8fc\uc18c \uac80\uc0c9'}
              aria-label={'\ubcf4\ud638\uc18c \uac80\uc0c9'}

            />
            <button
              type="button"
              onClick={submitSearch}
              disabled={!filtered.length}
              style={{ background: '#334155', color: '#fff', borderRadius: 8, padding: '10px 22px', fontSize: 14, fontWeight: 600, flexShrink: 0, opacity: filtered.length ? 1 : 0.5 }}
            >
              {'\uac80\uc0c9'}
            </button>
            {keyword && (
              <button type="button" onClick={() => {
                setKeyword('')
                setSelected(null)
                setExpandedPlace(null)
                setLimit(LIST_STEP)
              }} style={{ color: '#64748b', padding: '6px 12px' }}>
                {'\ucd08\uae30\ud654'}
              </button>
            )}
          </div>
          <div className="directory-filters">
            <label>지역<select value={region} onChange={e => pickRegion(e.target.value)} aria-label="시·도"><option>{ALL}</option>{regionOptions.map(r => <option key={r}>{r}</option>)}</select>
              <select value={district} onChange={e => pickDistrict(e.target.value)} disabled={region === ALL} aria-label="시·군·구"><option>{ALL_DISTRICT}</option>{districtOptions.map(d => <option key={d}>{d}</option>)}</select></label>
            <span className="directory-count">보호센터 <strong>{filtered.length}</strong>곳 · {baseLabel}에서 가까운 순{me ? ` (오차 약 ${distanceLabel(me.accuracy / 1000)})` : ''}</span>
            <button type="button" className="locate-button" onClick={locate} disabled={locating === 'busy'}><Icon name="pin" size={15} />{locating === 'busy' ? '위치를 찾는 중…' : me ? '내 위치 다시 찾기' : '내 위치에서 가까운 순'}</button>
          </div>
          </div>
          {compact && <div className="mobile-directory-view" role="group" aria-label="보호센터 보기 방식"><button className={!mapView ? 'selected' : ''} aria-pressed={!mapView} onClick={() => setMapView(false)}><Icon name="grid" size={17} />목록으로</button><button className={mapView ? 'selected' : ''} aria-pressed={mapView} onClick={() => setMapView(true)}><Icon name="pin" size={17} />지도로</button></div>}
          <div className="directory-layout">
            <div className="directory-list">
              {filtered.length === 0 && (
                <div role="status" style={{ textAlign: 'center', padding: '48px 20px', color: '#64748b' }}>
                  <strong>{'\uac80\uc0c9 \uacb0\uacfc\uac00 \uc5c6\uc5b4\uc694'}</strong>
                  <p style={{ marginTop: 10 }}>{'\ub2e4\ub978 \uc774\ub984\uc774\ub098 \uc8fc\uc18c\ub85c \uac80\uc0c9\ud574 \ubcf4\uc138\uc694.'}</p>
                </div>
              )}
              {list.map(s => <article id={`shelter-card-${s.regNo}`} key={s.regNo} className={`directory-card ${current?.regNo === s.regNo ? 'selected-center' : ''}`}>
                <div className="directory-card-top"><span>{s.sido} {s.sigungu}</span>{away(s.regNo) && <span className="distance-badge">{away(s.regNo)}</span>}</div>
                <button className="center-name" onClick={() => choose(s.regNo)} aria-pressed={current?.regNo === s.regNo}>{s.name}<Icon name="pin" size={17} /></button>
                {s.tel && <p>전화 <a href={`tel:${s.tel}`}>{s.tel}</a></p>}
                <div className="directory-card-bottom"><span>보호 중인 친구 <b>{s.animalCount}마리</b></span><button onClick={() => onFind(s)} disabled={!s.animalCount}>이 센터 아이들 보기<Icon name="arrow" size={15} /></button></div>
              </article>)}
              {filtered.length > visibleLimit && <button className="load-more" onClick={() => setLimit(visibleLimit + LIST_STEP)}>보호센터 더 보기 <span>{list.length} / {filtered.length}</span><Icon name="plus" size={15} /></button>}
            </div>
            <aside className="directory-map" style={{ position: 'relative', top: 0 }}>
              <div className="directory-map-toolbar">
                <div className="directory-legend">
                  <span><i className="legend-shelter" />{'\ubcf4\ud638\uc18c'}</span>
                  <span><i className="legend-selected" />{'\uc120\ud0dd'}</span>
                  <span><i className="legend-cluster">12</i>{'\ub3d9\ubb3c \uc218 \ud569\uacc4'}</span>
                  <span><i className="legend-origin" />{'\uac80\uc0c9 \uae30\uc900\uc810'}</span>
                </div>
                <button type="button" className="directory-reset-map" onClick={() => {
                  setKeyword('')
                  setRegion(ALL)
                  setDistrict(ALL_DISTRICT)
                  setSelected(null)
                  setExpandedPlace(null)
                  setMapBase(null)
                  setLimit(LIST_STEP)
                  setFocus({ lat: 35.85, lng: 127.75, zoom: 7 })
                }}>
                  {'\uc804\uad6d \ubcf4\uae30'}
                </button>
              </div>
              {expandedShelters.length > 1 && (
                <div style={{ position: 'absolute', top: 90, right: 16, width: "calc(100% - 72px)", maxWidth: 340, zIndex: 1001, background: '#fff', border: '1px solid #bac6ae', borderRadius: 12, padding: 12, boxShadow: '0 4px 16px #0002', maxHeight: 260, overflowY: 'auto' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                    <strong>{expandedShelters.length}개 보호센터</strong>
                    <button type="button" onClick={() => setExpandedPlace(null)} aria-label="닫기">×</button>
                  </div>
                  {expandedShelters.map(s => (
                    <button
                      key={s.regNo}
                      type="button"
                      onClick={() => { choose(s.regNo); setExpandedPlace(null) }}
                      style={{ display: 'flex', width: '100%', justifyContent: 'space-between', gap: 12, padding: 10, marginBottom: 4, borderRadius: 8, background: selected === s.regNo ? '#e4ebda' : '#f6f7f3' }}
                    >
                      <span>{s.name}</span>
                      <span>{s.animalCount}마리</span>
                    </button>
                  ))}
                </div>
              )}
              <KoreaMap cluster searchPoint={mapBase} onMapClick={p => { setExpandedPlace(null); setMapBase(p); setSelected(null); setLimit(LIST_STEP) }} label="보호센터 지도" markers={markers} selectedId={selected && currentPlace ? currentPlace.id : null} onSelect={(id, memberIds) => {
                if (memberIds?.length) {
                  setSelected(null)
                  setExpandedPlace(memberIds)
                  return
                }
                const place = places.find(p => p.id === id)
                if (!place) return
                setSelected(place.items[0].regNo)
                setExpandedPlace(place.items.length > 1 ? [id] : null)
              }} me={me} focus={focus} height={compact ? 350 : 535} />
              {locating === 'denied' && <p className="locate-status">위치를 가져오지 못했어요. 브라우저의 위치 권한을 확인해 주세요. 지금은 {DEFAULT_BASE.label} 기준이에요.</p>}
              {current && <div className="selected-center-info"><span className="soft-icon"><Icon name="pin" size={22} /></span><div><strong>{current.name}</strong><p>{current.addr}{away(current.regNo) && ` · ${away(current.regNo)}`}</p><small>{currentPoint?.precision === 'region' ? '지도 위치는 대략이에요 · ' : !currentPoint ? '지도에 위치가 없어요 · ' : ''}운영 시간은 보호소에 확인해 주세요</small></div><button className="icon-button" onClick={() => onFind(current)} disabled={!current.animalCount} aria-label={`${current.name}의 아이들 보기`}><Icon name="arrow" /></button></div>}
              {currentPlace && currentPlace.items.length > 1 && <div className="same-place"><span>같은 곳에 등록된 보호센터 {currentPlace.items.length}곳 · 시·군마다 따로 등록돼요</span>
                {currentPlace.items.map(s => <button key={s.regNo} onClick={() => onFind(s)} disabled={!s.animalCount}>{s.name}<small>{s.animalCount}마리</small><Icon name="arrow" size={13} /></button>)}
              </div>}
              <p className="reference-note">보호센터 위치는 공공데이터 API에서 제공한 좌표이며, 품질 검사에 통과한 위치만 표시해요. 내 위치는 화면에서만 쓰고 저장하지 않아요.</p>
            </aside>
          </div>
        </>}
  </section>
}
