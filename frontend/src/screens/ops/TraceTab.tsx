'use client'

import { useState } from 'react'
import { opsApi } from '@/lib/ops-api'
import type { OpsTrace, TraceItem, TraceKind, TraceSeverity, TraceStep } from '@/types/ops'
import { fmtMs, fmtNum, fmtTime, fmtUsd } from './format'
import { ErrorCard } from './OverviewTab'
import { type Loaded, useOpsData } from './useOps'

/**
 * 탭2 자연어·챗봇 추적 (2026-12-09). 읽는 표: chat_turn(012) · rewrite_trace(018).
 * 자동으로 다시 읽지 않는다. 위의 새로고침 버튼(이 탭만)으로 다시 읽는다.
 */

const SEVERITY: Record<TraceSeverity, { text: string; tone: string }> = {
  urgent: { text: '긴급', tone: 'bad' },
  check: { text: '점검', tone: 'warn' },
  judge: { text: '판단', tone: 'info' },
}
const KIND_TEXT: Record<TraceKind, string> = { chat: '챗봇', rewrite: 'Rewrite' }
const STEP_TONE: Record<TraceStep['status'], string> = { ok: 'ok', warn: 'warn', error: 'bad', skip: 'none' }

type Filter = 'problems' | 'chat' | 'rewrite'

export function TraceTab({ trace, onUnauthorized }: { trace: Loaded<OpsTrace>; onUnauthorized: () => void }) {
  const [open, setOpen] = useState(true)
  const [filter, setFilter] = useState<Filter>('problems')
  const [picked, setPicked] = useState<{ kind: TraceKind; id: string } | null>(null)

  const { data, error, loading } = trace
  if (loading && !data) return <p className="ops-muted ops-pad">불러오는 중…</p>
  if (error && !data) return <ErrorCard message={error.message} onRetry={trace.reload} />
  if (!data) return null

  const k = data.kpis
  const urgent = data.todos.filter(t => t.severity === 'urgent').reduce((n, t) => n + t.count, 0)
  const todoTotal = data.todos.reduce((n, t) => n + t.count, 0)
  const items = data.items.filter(i => (filter === 'problems' ? i.severity !== null : i.kind === filter))
  const problemCount = data.items.filter(i => i.severity !== null).length
  const choose = (kind: TraceKind, id: string) => {
    setPicked({ kind, id })
    requestAnimationFrame(() => document.getElementById('ops-trace-detail')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }))
  }

  return (
    <div className={`ops-stack${loading ? ' is-loading' : ''}`}>
      {(!data.ready.chat || !data.ready.rewrite) && (
        <div className="ops-card ops-notice ops-notice-warn">
          {!data.ready.chat && <p>챗봇 기록 표(chat_turn)가 없어요. 마이그레이션 012 적용이 필요해요.</p>}
          {!data.ready.rewrite && <p>자연어 처리 기록 표(rewrite_trace)가 없어요. 마이그레이션 018 을 사람이 적용하면 다음 검색부터 쌓여요.</p>}
        </div>
      )}

      <section className="ops-kpis ops-kpis-5" aria-label="핵심 숫자">
        <Kpi label="챗봇 턴" value={fmtNum(k.chatTurns)} sub={`세션 ${fmtNum(k.sessions)}개`} accent="info" />
        <Kpi label="자연어 검색" value={fmtNum(k.rewrites)} sub="Query Rewrite 호출" accent="info" />
        <Kpi label="고정 문구·원문 검색" value={fmtNum(k.fallbacks)} sub={k.fallbackRate === null ? '—' : `전체의 ${(k.fallbackRate * 100).toFixed(1)}%`} accent={k.fallbacks ? 'warn' : 'ok'} />
        <Kpi label="보안 의심" value={fmtNum(k.security)} sub="지시를 바꾸려는 말" accent={k.security ? 'bad' : 'ok'} bad={k.security > 0} />
        <Kpi label="LLM 비용" value={fmtUsd(k.costUsd, 3)} sub={`호출 ${fmtNum(k.llmCalls)} · 실패 ${fmtNum(k.llmErrors)} · p95 ${fmtMs(k.p95LatencyMs)}`} accent="warn" />
      </section>

      <section className={`ops-card${urgent ? ' ops-card-bad' : ''}`}>
        <button type="button" className="ops-todo-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="ops-row">
            <span aria-hidden="true" className="ops-todo-arrow">{open ? '▾' : '▸'}</span>
            <span className={`ops-h2 ops-m0${urgent ? ' ops-bad' : ''}`}>사람이 확인할 일 {fmtNum(todoTotal)}건</span>
            {urgent > 0 && <span className="ops-pill ops-pill-bad">긴급 {fmtNum(urgent)}</span>}
          </span>
          <span className="ops-muted ops-small">{open ? '접기' : '펴기'}</span>
        </button>
        {open && (
          data.todos.length === 0
            ? <p className="ops-muted ops-mt">확인할 일이 없어요.</p>
            : (
              <ul className="ops-todos">
                {data.todos.map(t => (
                  <li key={t.code} className={`ops-todo ops-todo-${SEVERITY[t.severity].tone}`}>
                    <span className={`ops-pill ops-pill-${SEVERITY[t.severity].tone} ops-pill-sq`}>{SEVERITY[t.severity].text}</span>
                    <div className="ops-min0">
                      <b>{t.label} · {fmtNum(t.count)}건</b>
                      <div className="ops-small ops-muted">{t.kinds.map(x => KIND_TEXT[x]).join(' · ')} · 최근: {t.samples.map(s => `「${s.text}」`).join(' ')}</div>
                    </div>
                    <button type="button" className="ops-btn ops-btn-ghost" onClick={() => choose(t.samples[0].kind, t.samples[0].id)}>최근 건 보기</button>
                  </li>
                ))}
              </ul>
            )
        )}
      </section>

      <div className="ops-split ops-split-trace">
        <section className="ops-card">
          <div className="ops-panel-head">
            <h2 className="ops-h2">추적 목록</h2>
            <span className="ops-muted ops-small">문제 있는 건이 위로 · {fmtTime(data.readAt, false)} 기준</span>
          </div>
          <div className="ops-row ops-mb" role="group" aria-label="목록 거르기">
            {([['problems', `문제만 ${problemCount}`], ['chat', `챗봇 ${k.chatTurns}`], ['rewrite', `Rewrite ${k.rewrites}`]] as [Filter, string][]).map(([f, text]) => (
              <button key={f} type="button" className={`ops-seg${filter === f ? ' is-on' : ''}`} aria-pressed={filter === f} onClick={() => setFilter(f)}>{text}</button>
            ))}
          </div>
          {items.length === 0 && <p className="ops-muted">해당하는 기록이 없어요.</p>}
          <ul className="ops-trace-list">
            {items.map(i => <TraceRow key={`${i.kind}:${i.id}`} item={i} on={picked?.kind === i.kind && picked.id === i.id} onPick={() => choose(i.kind, i.id)} />)}
          </ul>
          {data.total > data.items.length && <p className="ops-foot">최근 {data.items.length}건만 보여요 (전체 {fmtNum(data.total)}건).</p>}
        </section>
        <section className="ops-card ops-card-focus" id="ops-trace-detail">
          {picked
            ? <TraceDetail key={`${picked.kind}:${picked.id}`} kind={picked.kind} id={picked.id} onUnauthorized={onUnauthorized} />
            : <p className="ops-muted">왼쪽 목록이나 확인할 일에서 한 건을 고르면 입력부터 결과까지 단계별로 보여요.</p>}
        </section>
      </div>
      <p className="ops-foot">보안 의심은 사용자 말에서 지시를 바꾸려는 말을 규칙으로 찾아 표시만 해요(막는 것은 프롬프트·근거 검증). 사용자 말의 전화번호는 [번호]로 가려 저장돼요.</p>
    </div>
  )
}

function Kpi({ label, value, sub, accent, bad }: { label: string; value: string; sub: string; accent: string; bad?: boolean }) {
  return (
    <div className={`ops-kpi2 ops-accent-${accent}${bad ? ' is-bad' : ''}`}>
      <div className="ops-kpi2-head"><span>{label}</span></div>
      <strong className={bad ? 'ops-bad' : ''}>{value}</strong>
      <span className="ops-muted ops-small">{sub}</span>
    </div>
  )
}

function TraceRow({ item, on, onPick }: { item: TraceItem; on: boolean; onPick: () => void }) {
  const sev = item.severity ? SEVERITY[item.severity] : null
  const meta = [item.kind === 'chat' ? `의도 ${item.outcome}` : item.outcome === 'model' ? '모델 처리' : '원문 그대로',
    item.fallbackReason !== item.outcome ? item.fallbackReason : null, item.tab, fmtMs(item.latencyMs), item.costUsd !== null ? fmtUsd(item.costUsd, 4) : null].filter(Boolean).join(' · ')
  return (
    <li>
      <button type="button" className={`ops-trow ops-trow-${sev?.tone ?? 'none'}${on ? ' is-on' : ''}`} onClick={onPick} aria-pressed={on}>
        <span className="ops-trow-top">
          <span className="ops-row">
            <span className="ops-pill ops-pill-none ops-pill-sq">{KIND_TEXT[item.kind]}</span>
            {sev && <span className={`ops-pill ops-pill-${sev.tone} ops-pill-sq`}>{sev.text}</span>}
          </span>
          <span className="ops-muted ops-small">{fmtTime(item.at, false)}</span>
        </span>
        <span className="ops-trow-text">「{item.text}」</span>
        <span className="ops-small ops-muted">{meta}</span>
      </button>
    </li>
  )
}

function TraceDetail({ kind, id, onUnauthorized }: { kind: TraceKind; id: string; onUnauthorized: () => void }) {
  const d = useOpsData(s => opsApi.traceOne(kind, id, s), [kind, id], onUnauthorized)
  if (d.loading && !d.data) return <p className="ops-muted">불러오는 중…</p>
  if (d.error) return <ErrorCard message={d.error.message} onRetry={d.reload} />
  if (!d.data) return null
  const t = d.data
  return (
    <>
      <div className="ops-panel-head">
        <h2 className="ops-h2">처리 추적 · {KIND_TEXT[kind]}{kind === 'chat' ? ` 턴 ${id.split(':').at(-1)}` : ` #${id}`}</h2>
        <span className="ops-muted ops-small">{kind === 'chat' ? `세션 ${id.slice(0, 8)}… · ` : ''}{fmtTime(t.at)}{t.costUsd !== null ? ` · ${fmtUsd(t.costUsd, 4)}` : ''}</span>
      </div>
      {t.problemLabels.length > 0 && (
        <div className="ops-row ops-mb">{t.problemLabels.map(p => <span key={p} className={`ops-pill ops-pill-${t.severity ? SEVERITY[t.severity].tone : 'none'}`}>{p}</span>)}</div>
      )}
      <ol className="ops-steps">
        {t.steps.map(s => (
          <li key={s.name} className={`ops-stepline ops-stepline-${STEP_TONE[s.status]}`}>
            <span className="ops-stepline-dot" aria-hidden="true" />
            <div className="ops-min0">
              <div className="ops-stepline-head"><b>{s.name}</b><span className="ops-small ops-muted">{llmText(s.llm) ?? (s.status === 'skip' ? '건너뜀' : '')}</span></div>
              <Detail detail={s.detail} />
            </div>
          </li>
        ))}
      </ol>
    </>
  )
}

function llmText(llm: Record<string, unknown> | null) {
  if (!llm) return null
  const parts = [llm.model, llm.prompt_version, llm.status !== 'ok' ? `${llm.status}${llm.error_code ? ` ${llm.error_code}` : ''}` : null,
    typeof llm.latency_ms === 'number' ? fmtMs(llm.latency_ms) : null,
    typeof llm.prompt_tokens === 'number' ? `토큰 ${llm.prompt_tokens}/${llm.completion_tokens ?? 0}` : null,
    typeof llm.cost_usd === 'number' ? fmtUsd(llm.cost_usd, 4) : null]
  return parts.filter(Boolean).join(' · ')
}

const DETAIL_LABELS: Record<string, string> = {
  text: '말', tab: '탭', focus: '보던 공고', suggestionId: '선택 카드', securityHits: '보안 규칙', flags: '표시',
  intent: '의도', conditions: '조건', restText: '남은 문장', shown: '보인 카드', rawAnswer: '모델 원래 답',
  kept: '남은 문장(검증 뒤)', dropped: '버린 문장 수', fallbackReason: '고정 문구 이유', suggestions: '선택 카드',
  latencyMs: '전체 지연', promptVersion: '질문지', changes: '바꾼 말', source: '출처',
}

function Detail({ detail }: { detail: Record<string, unknown> }) {
  const rows = Object.entries(detail).filter(([, v]) => !isEmpty(v))
  if (rows.length === 0) return null
  return (
    <dl className="ops-kv ops-small">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{DETAIL_LABELS[k] ?? k}</dt>
          <dd>{k === 'latencyMs' && typeof v === 'number' ? fmtMs(v) : typeof v === 'string' || typeof v === 'number' ? String(v) : <code className="ops-pre">{JSON.stringify(compact(v), null, 1)}</code>}</dd>
        </div>
      ))}
    </dl>
  )
}

function isEmpty(v: unknown) {
  return v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0) ||
    (typeof v === 'object' && !Array.isArray(v) && Object.keys(compact(v) as object).length === 0)
}

/** 빈 값(null·빈 목록·빈 문자열) 칸을 뺀 조건 */
function compact(v: unknown): unknown {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return v
  return Object.fromEntries(Object.entries(v as Record<string, unknown>).filter(([, x]) => !(x === null || x === '' || (Array.isArray(x) && x.length === 0))))
}
