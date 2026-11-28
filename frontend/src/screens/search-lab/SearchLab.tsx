'use client'

import { useEffect, useMemo, useState } from 'react'
import { ApiError, fetchLabNotices, fetchLabScores, type LabNotice, type LabScores } from '@/lib/api'
import { useTagCatalogs } from '@/hooks/useTagCatalog'
import { histogram, type LabRow, METHODS, type MethodKey, type Scored, score, split, stat, type Stat } from './lab-score'

/**
 * 로컬 검색 품질 실험실 (/lab). 개발 서버에서만 열린다(app/lab/page.tsx).
 * 한 번 검색하면 후보 전체의 글·사진 유사도를 받고, 결합 방식·임계치·태그 방식 버튼은 다시 부르지 않고 바로 다시 계산한다.
 * 결정할 것: RRF / z합 0.7:0.3 / 0.8:0.2 중 무엇을 쓸지, 기본 노출 임계치(0.7~0.75)와 더보기 구간.
 */
const THRESHOLDS = [null, 0.65, 0.68, 0.7, 0.72, 0.75, 0.8] as const
const GAP = 0.03 // 더보기 폭 고정 (11-28 결정): 임계치 바로 아래 0.03 구간
const PAGE = 8
const SPECIES = [['', '전체'], ['dog', '개'], ['cat', '고양이']] as const
const TAG_STEP = { all: '모두 맞음', some: '일부 맞음', unknown: '태그 없음', other: '다른 태그' } as const

type Result = { data: LabScores; rows: LabRow[]; text: string; photo: boolean; tags: string[]; at: number; ms: number }

const f3 = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toFixed(3))
const z2 = (v: number | null) => (v === null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}`)
const rk = (v: number | null) => (v === null ? '—' : `${v.toLocaleString()}위`)

export function SearchLab() {
  const [text, setText] = useState('')
  const [photo, setPhoto] = useState<File | null>(null)
  const [species, setSpecies] = useState<'' | 'dog' | 'cat'>('dog')
  const [region, setRegion] = useState('')
  const [tags, setTags] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<Result | null>(null)

  const [method, setMethod] = useState<MethodKey>('z73')
  const [threshold, setThreshold] = useState<number | null>(0.7)
  const gap = GAP
  const [tagMode, setTagMode] = useState<'order' | 'all' | 'off'>('order')
  const [zMode, setZMode] = useState<'fixed' | 'live'>('fixed')
  const [shown, setShown] = useState(PAGE)
  const [notices, setNotices] = useState<Map<string, LabNotice>>(new Map())
  const catalogs = useTagCatalogs()
  const catalog = catalogs?.[species === 'cat' ? 'cat' : 'dog'] ?? null
  const photoUrl = useMemo(() => (photo ? URL.createObjectURL(photo) : null), [photo])
  useEffect(() => () => { if (photoUrl) URL.revokeObjectURL(photoUrl) }, [photoUrl])

  async function run() {
    if (!text.trim() && !photo) { setError('문장이나 사진을 넣어 주세요.'); return }
    setBusy(true); setError(null)
    const t0 = performance.now()
    try {
      const data = await fetchLabScores({ q: text, species: species || undefined, region: region ? region.split(/[,\s]+/).filter(Boolean) : undefined, tags }, photo)
      const rows: LabRow[] = data.rows.map(([id, t, i, slot, tag]) => ({ id, text: t, image: i, slot, tag }))
      setResult({ data, rows, text, photo: !!photo, tags, at: Date.now(), ms: Math.round(performance.now() - t0) })
      setNotices(new Map()); setShown(PAGE)
      // 입력에 맞는 방법으로 (글만·사진만이면 결합 버튼은 의미가 없음)
      if (!photo) setMethod('text')
      else if (!text.trim()) setMethod('image')
      else if (method === 'text' || method === 'image') setMethod('z73')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '검색하지 못했어요.')
    } finally { setBusy(false) }
  }

  const z = useMemo<{ text: Stat; image: Stat }>(() => {
    if (!result) return { text: { mean: 0, std: 1 }, image: { mean: 0, std: 1 } }
    if (zMode === 'fixed') return result.data.zFixed
    return { text: stat(result.rows.flatMap(r => (r.text === null ? [] : [r.text]))), image: stat(result.rows.flatMap(r => (r.image === null ? [] : [r.image]))) }
  }, [result, zMode])

  const m = METHODS.find(x => x.key === method)!
  const usable = (key: MethodKey) => {
    if (!result) return false
    const hasText = !!result.text.trim(), hasPhoto = result.photo
    const k = METHODS.find(x => x.key === key)!.kind
    return k === 'text' ? hasText : k === 'image' ? hasPhoto : hasText && hasPhoto
  }
  const ranked = useMemo(() => (result ? score(result.rows, m, z, result.tags.length ? tagMode : 'off') : []), [result, m, z, tagMode])
  const parts = useMemo(() => split(ranked, threshold, gap), [ranked, threshold, gap])
  const list = useMemo(() => [...parts.pass, ...parts.more], [parts])
  const visible = list.slice(0, shown)

  // 모든 방법을 같은 임계치로 비교 (상위 8개 기준)
  const compare = useMemo(() => {
    if (!result) return []
    const mine = new Set(ranked.slice(0, PAGE).map(r => r.id))
    return METHODS.filter(x => usable(x.key)).map(x => {
      const r = score(result.rows, x, z, result.tags.length ? tagMode : 'off')
      const s = split(r, threshold, gap)
      const top = (s.pass.length ? s.pass : r).slice(0, PAGE)
      const avg = (pick: (v: Scored) => number | null) => { const v = top.map(pick).filter((n): n is number => n !== null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null }
      return { key: x.key, label: x.label, pass: s.pass.length, more: s.more.length, text: avg(v => v.text), image: avg(v => v.image), tagAll: top.filter(v => v.tag === 'all').length, overlap: top.filter(v => mine.has(v.id)).length }
    })
  }, [result, z, tagMode, threshold, gap, ranked]) // eslint-disable-line react-hooks/exhaustive-deps

  const bins = useMemo(() => histogram(ranked.flatMap(r => (r.base === null ? [] : [r.base]))), [ranked])
  const maxBin = Math.max(1, ...bins.map(b => b.n))
  const top = ranked.find(r => r.base !== null)

  // 보이는 공고의 내용·근거
  const missing = visible.map(r => r.id).filter(id => !notices.has(id))
  const missingKey = missing.join(',')
  useEffect(() => {
    if (!result || !missingKey) return
    const controller = new AbortController()
    fetchLabNotices(missingKey.split(','), result.text, result.tags, controller.signal)
      .then(res => setNotices(prev => { const next = new Map(prev); res.items.forEach(i => next.set(i.desertionNo, i)); return next }))
      .catch(() => {})
    return () => controller.abort()
  }, [missingKey, result])

  const total = result?.rows.length ?? 0
  return <main className="lab">
    <header className="lab-head">
      <h1>검색 품질 실험실 <small>로컬 전용 · 서비스 화면에는 없음</small></h1>
      <p>한 번 검색하면 후보 전체의 글·사진 유사도를 받아 둡니다. 아래 버튼은 다시 검색하지 않고 바로 바뀝니다. 질의 임베딩은 같은 글·사진이면 서버가 다시 쓰지 않습니다.</p>
    </header>

    <section className="lab-input">
      <textarea value={text} onChange={e => setText(e.target.value)} placeholder="문장 (예: 겁이 많지만 사람을 좋아하는 아이)" rows={2} />
      <div className="lab-row">
        <label className="lab-file">사진<input type="file" accept="image/jpeg,image/png,image/webp,image/gif" onChange={e => setPhoto(e.target.files?.[0] ?? null)} /></label>
        {photoUrl && <span className="lab-photo"><img src={photoUrl} alt="질의 사진" /><button type="button" onClick={() => setPhoto(null)}>사진 빼기</button></span>}
        <label>종류<select value={species} onChange={e => { setSpecies(e.target.value as typeof species); setTags([]) }}>{SPECIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label>지역<input value={region} onChange={e => setRegion(e.target.value)} placeholder="서울,경기" size={10} /></label>
        <button type="button" className="lab-go" onClick={run} disabled={busy}>{busy ? '계산 중…' : '검색'}</button>
      </div>
      {catalog && catalog.categories.length > 0 && <div className="lab-row lab-tags">
        태그 {catalog.categories.map(c => <span key={c.key}><b>{c.label}</b>{c.tags.map(t => <label key={t.code}><input type="checkbox" checked={tags.includes(t.code)} onChange={e => setTags(prev => e.target.checked ? [...prev, t.code] : prev.filter(x => x !== t.code))} />{t.label}</label>)}</span>)}
        <small>태그를 바꾸면 다시 검색해 주세요</small>
      </div>}
      {error && <p className="lab-error">{error}</p>}
    </section>

    {result && <>
      <section className="lab-controls">
        <div><b>결합</b>{METHODS.map(x => <button key={x.key} type="button" className={x.key === method ? 'on' : ''} disabled={!usable(x.key)} onClick={() => { setMethod(x.key); setShown(PAGE) }}>{x.label}</button>)}</div>
        <div><b>임계치</b>{THRESHOLDS.map(t => <button key={String(t)} type="button" className={t === threshold ? 'on' : ''} onClick={() => { setThreshold(t); setShown(PAGE) }}>{t === null ? '없음' : `≥ ${t.toFixed(2)}`}</button>)}</div>
        <div><b>더보기 폭</b><span className="fixed">−{GAP.toFixed(2)} 고정</span></div>
        {result.tags.length > 0 && <div><b>태그</b>{([['order', '순서 (서비스)'], ['all', '모두 맞음만'], ['off', '태그 무시']] as const).map(([k, l]) => <button key={k} type="button" className={k === tagMode ? 'on' : ''} onClick={() => setTagMode(k)}>{l}</button>)}</div>}
        {(m.kind === 'z') && <div><b>z 기준</b><button type="button" className={zMode === 'fixed' ? 'on' : ''} onClick={() => setZMode('fixed')}>고정 (11-25 전체)</button><button type="button" className={zMode === 'live' ? 'on' : ''} onClick={() => setZMode('live')}>이번 후보</button>
          <small>글 {z.text.mean.toFixed(3)}±{z.text.std.toFixed(3)} · 사진 {z.image.mean.toFixed(3)}±{z.image.std.toFixed(3)}</small></div>}
      </section>

      <section className="lab-summary">
        <div className="lab-stats">
          <p>필터 통과 <b>{result.data.filtered.toLocaleString()}</b>건 · 글 벡터 {result.rows.filter(r => r.text !== null).length.toLocaleString()} · 사진 벡터 {result.rows.filter(r => r.image !== null).length.toLocaleString()} · {result.ms.toLocaleString()}ms</p>
          <p><b>{m.label}</b> · 임계치는 <b>{m.kind === 'text' ? '글 유사도' : m.kind === 'image' ? '사진 유사도' : `가중 평균 유사도 (글 ${m.wText} : 사진 ${m.wImage})`}</b>에 겁니다 · 가장 높은 값 {f3(top?.base)}</p>
          <p className="lab-split">
            <span className="pass">기본 노출 {threshold === null ? total.toLocaleString() : parts.pass.length.toLocaleString()}</span>
            {threshold !== null && <><span className="more">더보기 {parts.more.length.toLocaleString()} ({(threshold - gap).toFixed(2)} ~ {threshold.toFixed(2)})</span><span className="rest">숨김 {parts.rest.length.toLocaleString()}</span></>}
          </p>
          {threshold !== null && parts.pass.length === 0 && <p className="lab-warn">이 임계치를 넘는 공고가 없습니다. 이 질의의 최고 값은 {f3(top?.base)}입니다.</p>}
        </div>
        <div className="lab-hist" aria-label="기준 유사도 분포">
          {bins.map(b => <span key={b.at} className={threshold !== null && b.at + 0.0001 >= threshold ? 'over' : threshold !== null && b.at + 0.0001 >= threshold - gap ? 'near' : ''} title={`${b.at.toFixed(3)}~ : ${b.n}건`}>
            <i style={{ height: `${Math.max(b.n ? 4 : 0, (b.n / maxBin) * 100)}%` }} /><em>{Math.round(b.at * 1000) % 50 === 0 ? b.at.toFixed(2) : ''}</em></span>)}
        </div>
      </section>

      <section className="lab-compare">
        <table>
          <thead><tr><th>방법</th><th>기본 노출</th><th>더보기</th><th>상위 8 글 유사도</th><th>상위 8 사진 유사도</th>{result.tags.length > 0 && <th>상위 8 태그 모두 맞음</th>}<th>지금 방법과 겹침</th></tr></thead>
          <tbody>{compare.map(c => <tr key={c.key} className={c.key === method ? 'on' : ''} onClick={() => setMethod(c.key)}>
            <td>{c.label}</td><td>{threshold === null ? '—' : c.pass.toLocaleString()}</td><td>{threshold === null ? '—' : c.more.toLocaleString()}</td><td>{f3(c.text)}</td><td>{f3(c.image)}</td>{result.tags.length > 0 && <td>{c.tagAll}/8</td>}<td>{c.overlap}/8</td>
          </tr>)}</tbody>
        </table>
      </section>

      <section className="lab-list">
        {visible.map((r, i) => <LabCard key={r.id} rank={i + 1} r={r} n={notices.get(r.id)} tier={parts.more.includes(r) ? 'more' : 'pass'} method={m.label} kind={m.kind} total={total} />)}
        {list.length > shown && <button type="button" className="lab-more" onClick={() => setShown(s => s + PAGE)}>
          더보기 ({shown} / {list.length.toLocaleString()}{shown >= parts.pass.length && threshold !== null ? ' · 지금부터 더보기 구간' : ''})</button>}
        {!list.length && <p className="lab-warn">보여 줄 공고가 없습니다.</p>}
      </section>
    </>}
  </main>
}

function LabCard({ rank, r, n, tier, method, kind, total }: { rank: number; r: Scored; n?: LabNotice; tier: 'pass' | 'more'; method: string; kind: string; total: number }) {
  const slotIndex = n && r.slot !== null ? n.imageSlots.indexOf(r.slot) : -1
  const img = n ? (slotIndex >= 0 ? n.photos[slotIndex] : n.thumbnail) : null
  return <article className={`lab-card ${tier}`}>
    <div className="lab-card-photo">{img ? <img src={img} alt="" loading="lazy" /> : <span>사진 없음</span>}{slotIndex >= 0 && <em>{slotIndex + 1}번 사진</em>}</div>
    <div className="lab-card-body">
      <h3><span className="lab-rank">#{rank}</span>{n ? `${n.breed ?? ''} · ${n.sex === 'M' ? '수컷' : n.sex === 'F' ? '암컷' : '성별 미상'}${n.birthYear ? ` · ${n.birthYear}년생` : ''}${n.weightKg ? ` · ${n.weightKg}kg` : ''}` : '불러오는 중…'}
        {tier === 'more' && <small className="lab-tier">더보기 구간</small>}
        <a href={`/animals/${r.id}`} target="_blank" rel="noreferrer">{r.id}</a></h3>
      <dl className="lab-scores">
        <div><dt>기준</dt><dd><b>{f3(r.base)}</b></dd></div>
        <div><dt>글</dt><dd>{f3(r.text)} <small>{rk(r.textRank)}</small></dd></div>
        <div><dt>사진</dt><dd>{f3(r.image)} <small>{rk(r.imageRank)}</small></dd></div>
        <div><dt>z글 / z사진</dt><dd>{z2(r.zText)} / {z2(r.zImage)}</dd></div>
        <div><dt>{method} 점수</dt><dd>{r.score === null ? '—' : kind === 'rrf' ? r.score.toFixed(5) : r.score.toFixed(3)}</dd></div>
        {r.tag && <div><dt>태그</dt><dd>{TAG_STEP[r.tag]}</dd></div>}
      </dl>
      <p className="lab-why">{reason(r, n, total)}</p>
      {n?.specialMark && <p className="lab-mark"><b>특징</b> {highlight(n.specialMark, n.textEvidence.flatMap(e => e.hits))}</p>}
    </div>
  </article>
}

/** 근거 문장: 점수가 어디서 왔는지 (규칙으로 만듦) */
function reason(r: Scored, n: LabNotice | undefined, total: number) {
  const out: string[] = []
  if (r.text !== null) {
    const ev = n?.textEvidence[0]
    out.push(`글 유사도 ${r.text.toFixed(3)}로 후보 ${total.toLocaleString()}건 중 ${rk(r.textRank)}`
      + (ev ? `. ${ev.field} '${ev.phrase}'에서 '${ev.hits.join('·')}'이(가) 겹쳐요` : n ? '. 공고 글에 질의 말이 그대로 나오지는 않아요(뜻으로 가까움)' : ''))
  }
  if (r.image !== null) {
    const idx = n && r.slot !== null ? n.imageSlots.indexOf(r.slot) + 1 : null
    out.push(`사진은 ${idx ? `${idx}번 사진` : '가장 닮은 사진'}이 ${r.image.toFixed(3)}로 ${rk(r.imageRank)}`)
  }
  if (r.text === null && r.image === null) out.push('벡터가 없어 순위가 매겨지지 않았어요')
  for (const t of n?.tagEvidence ?? []) out.push(`${t.category} ${t.wanted.join('·')} ${t.result}${t.have.length && t.result !== '맞음' ? ` (이 아이: ${t.have.join('·')})` : ''}`)
  return out.join(' · ') + '.'
}

function highlight(text: string, hits: string[]) {
  const words = [...new Set(hits)].filter(Boolean).sort((a, b) => b.length - a.length)
  if (!words.length) return text
  const re = new RegExp(`(${words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'g')
  return text.split(re).map((p, i) => (words.includes(p) ? <mark key={i}>{p}</mark> : p))
}
