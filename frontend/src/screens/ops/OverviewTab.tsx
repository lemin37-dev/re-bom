'use client'

import { useMemo, useState } from 'react'
import { loadErd } from '@/lib/ops-api'
import type { OpsDay, OpsDayCard, OpsDayReason, OpsEnv, OpsModelRow, SilverBadge } from '@/types/ops'
import { AnimalTrace } from './AnimalTrace'
import { FailureDrill, type DrillGroup } from './FailureDrill'
import { cardName, techName, goldGroups, diff, enumNotes, fmtNum, fmtSec, fmtDay, fmtMs, fmtTime, fmtUsd, stageLabel, stageLayer } from './format'
import { type Loaded, useOpsData } from './useOps'

/**
 * 탭1 수집·처리 현황 (2026-12-09 재설계). 기준은 날짜(KST 수집일) 하나, 전일 대비는 전날 같은 지표.
 * 카드는 '이 단계가 다룬 건수' 하나 + 결과 줄. 입력 → 출력 화살표는 쓰지 않는다
 * (같은 실행의 입력·출력을 어제 → 오늘로 읽는 오해가 있었다).
 */

const GROUPS: Record<DrillGroup, { title: string; blockingOnly?: boolean; source: string }> = {
  collect: { title: '수집 실패', source: '출처 ops_failure (수집 manifest·사진 기록에서 요약 태스크가 씀)' },
  clean: { title: '정제 차단', blockingOnly: true, source: '출처 ops_failure · 실행을 멈춘 건만 (값 보류는 세지 않음)' },
  model: { title: '모델 처리 실패', source: '건별은 Gold 처리 로그에 있어요. 지금 화면은 단계 요약의 실패 수만 보여요' },
  sync: { title: 'RDS 동기화 실패', source: '출처 ops_failure (동기화 경로별)' },
}

const LAYERS = [
  { key: 'bronze', title: 'BRONZE' },
  { key: 'silver', title: 'SILVER' },
  { key: 'gold', title: 'GOLD' },
  { key: 'rds', title: 'RDS' },
] as const

const BADGE: Record<SilverBadge['state'], { text: string; tone: Tone }> = {
  published: { text: '발행 완료', tone: 'ok' },
  rds_behind: { text: 'RDS 뒤처짐', tone: 'warn' },
  blocked: { text: '발행 차단', tone: 'bad' },
  pending: { text: '발행 전', tone: 'none' },
  none: { text: '기록 없음', tone: 'none' },
}

type Tone = 'ok' | 'warn' | 'bad' | 'none' | 'info'

function groupOf(stage: string): DrillGroup {
  const layer = stageLayer(stage)
  return layer === 'bronze' ? 'collect' : layer === 'silver' ? 'clean' : layer === 'gold' ? 'model' : 'sync'
}

export function OverviewTab({ env, day, onUnauthorized }: { env: OpsEnv; day: Loaded<OpsDay>; onUnauthorized: () => void }) {
  const [drill, setDrill] = useState<{ group: DrillGroup; stage: string | null } | null>(null)
  const [trace, setTrace] = useState<string | null>(null)
  const erd = useOpsData(() => loadErd(), [], onUnauthorized)
  const reasonNotes = useMemo(() => enumNotes(erd.data?.tables, 'ops_failure', 'reason_code'), [erd.data])

  const { data, error, loading } = day
  if (loading && !data) return <p className="ops-muted ops-pad">불러오는 중…</p>
  if (error && !data) return <ErrorCard message={error.message} onRetry={day.reload} />
  if (!data) return null

  const pick = (stage: string) => {
    setDrill({ group: groupOf(stage), stage })
    requestAnimationFrame(() => document.getElementById('ops-drill')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  const drillReasons = drill ? data.reasons.filter(r => groupOf(r.stage) === drill.group && (!drill.stage || r.stage === drill.stage)) : []
  const drillRun = drillReasons.flatMap(r => r.runIds).sort().at(-1) ?? data.runIds.at(-1) ?? null
  const runCount = data.runIds.length

  return (
    <div className={`ops-stack${loading ? ' is-loading' : ''}`}>
      <Kpis data={data} />

      <section className="ops-card">
        <p className="ops-muted ops-small ops-mb">
          {fmtDay(data.date)} 하루 합계{runCount > 1 ? ` (실행 ${runCount}회)` : ''} · Bronze → Silver → Gold → RDS
          {runCount === 0 && ' · 이날 기록이 없어요'}
        </p>
        <div className="ops-layers">
          {LAYERS.map(l => (
            <Layer key={l.key} title={l.title} layer={l.key} stages={data.layers[l.key].stages}
                   badge={l.key === 'silver' ? data.layers.silver.badge : null} onPick={pick} />
          ))}
        </div>
      </section>

      <div className="ops-split">
        <FailurePanel reasons={data.reasons} notes={reasonNotes} onPick={r => pick(r.stage)} />
        <NoticePanel data={data} />
      </div>

      {drill && (
        <div id="ops-drill">
          <FailureDrill
            key={`${drill.group}:${drill.stage ?? ''}:${data.date}`}
            env={env}
            runId={drillRun}
            group={drill.group}
            title={GROUPS[drill.group].title}
            source={`${GROUPS[drill.group].source}${runCount > 1 ? ` · 건별은 이날 마지막 실행(${drillRun ?? '—'}) 기준` : ''}`}
            blockingOnly={Boolean(GROUPS[drill.group].blockingOnly)}
            reasons={drillReasons}
            stageFocus={drill.stage}
            onClearStage={() => setDrill({ ...drill, stage: null })}
            reasonNotes={reasonNotes}
            onTrace={no => { setTrace(no); requestAnimationFrame(() => document.getElementById('ops-trace')?.scrollIntoView({ behavior: 'smooth' })) }}
            onClose={() => setDrill(null)}
            onUnauthorized={onUnauthorized}
          />
        </div>
      )}

      <ModelTable rows={data.models} />

      <div id="ops-trace">
        <AnimalTrace key={trace ?? ''} env={env} initial={trace} onUnauthorized={onUnauthorized} reasonNotes={reasonNotes} />
      </div>
    </div>
  )
}

// ───────── KPI ─────────

function Delta({ value, money, goodWhenUp = true }: { value: number | null; money?: boolean; goodWhenUp?: boolean }) {
  if (value === null) return <span className="ops-pill ops-pill-none">어제 기록 없음</span>
  if (Math.abs(value) < (money ? 0.005 : 1)) return <span className="ops-pill ops-pill-none">변화 없음</span>
  const up = value > 0
  const text = money ? `${up ? '▲ +' : '▼ −'}$${Math.abs(value).toFixed(2)}` : `${up ? '▲ +' : '▼ −'}${fmtNum(Math.abs(value))}`
  const tone = money ? 'warn' : up === goodWhenUp ? 'ok' : 'bad'
  return <span className={`ops-pill ops-pill-${tone}`}>{text}</span>
}

function Kpis({ data }: { data: OpsDay }) {
  const k = data.kpis
  const p = data.prevKpis
  const n = data.notices
  return (
    <section className="ops-kpis" aria-label="핵심 숫자">
      <div className={`ops-kpi2 ops-accent-${k.failures > 0 || (k.missingStages ?? 0) > 0 ? 'bad' : 'ok'}${k.failures > 0 || (k.missingStages ?? 0) > 0 ? ' is-bad' : ''}`}>
        <div className="ops-kpi2-head">
          <span>실패</span>
          {k.blocking > 0 ? <span className="ops-pill ops-pill-bad">차단 {fmtNum(k.blocking)}</span> : <Delta value={diff(k.failures, p.failures)} goodWhenUp={false} />}
        </div>
        <strong className={k.failures > 0 ? 'ops-bad' : ''}>{fmtNum(k.failures)}건</strong>
        <span className="ops-muted ops-small">어제 {fmtNum(p.failures)}건 · 알려진 예외·재시도 성공 제외</span>
        {(k.missingStages ?? 0) > 0 && <span className="ops-bad ops-small ops-strong">실행 기록 없는 단계 {fmtNum(k.missingStages)}개</span>}
      </div>
      <div className="ops-kpi2 ops-accent-ok">
        <div className="ops-kpi2-head"><span>보호 중 공고</span><Delta value={diff(k.activeNotices, p.activeNotices)} /></div>
        <strong>{fmtNum(k.activeNotices)}</strong>
        <span className="ops-muted ops-small">
          어제 {fmtNum(p.activeNotices)}
          {n.new !== null && <> · 신규 <span className="ops-c-new">+{fmtNum(n.new)}</span></>}
          {n.removed !== null && <> / 종료 <span className="ops-c-del">−{fmtNum(n.removed)}</span></>}
        </span>
      </div>
      <div className="ops-kpi2 ops-accent-info">
        <div className="ops-kpi2-head"><span>모델 처리</span><Delta value={diff(k.modelHandled, p.modelHandled)} /></div>
        <strong>{k.modelHandled === null ? '—' : `${fmtNum(k.modelHandled)}건`}</strong>
        <span className="ops-muted ops-small">어제 {fmtNum(p.modelHandled)}건 · 실패 {fmtNum(k.modelFailed)}건</span>
      </div>
      <div className="ops-kpi2 ops-accent-warn">
        <div className="ops-kpi2-head"><span>모델 비용</span><Delta value={diff(k.costUsd, p.costUsd)} money /></div>
        <strong>{fmtUsd(k.costUsd)}</strong>
        <span className="ops-muted ops-small">
          어제 {fmtUsd(p.costUsd)}
          {k.costUsd !== null && k.modelHandled ? ` · 건당 ${fmtUsd(k.costUsd / k.modelHandled, 4)}` : ''}
        </span>
      </div>
    </section>
  )
}

// ───────── 영역별 단계 카드 ─────────

function layerSummary(stages: OpsDayCard[]): { text: string; tone: Tone } {
  if (stages.length === 0) return { text: '기록 없음', tone: 'none' }
  const failed = stages.filter(s => s.status === 'failed').length
  const warn = stages.filter(s => s.status === 'warn').length
  if (failed) return { text: `실패 ${failed}`, tone: 'bad' }
  if (warn) return { text: `주의 ${warn}`, tone: 'warn' }
  return { text: '정상', tone: 'ok' }
}

function Layer({ title, layer, stages, badge, onPick }: {
  title: string; layer: string; stages: OpsDayCard[]; badge: SilverBadge | null; onPick: (stage: string) => void
}) {
  const sum = badge ? BADGE[badge.state] : layerSummary(stages)
  const tip = badge?.publishSeq !== null && badge?.publishSeq !== undefined ? `발행 순번 ${badge.publishSeq}` : undefined
  return (
    <div className={`ops-layer ops-layer-${layer}`}>
      <div className="ops-layer-head">
        <span>{title}</span>
        <span className={`ops-pill ops-pill-${sum.tone}`} title={tip}>{sum.text}</span>
      </div>
      {stages.length === 0 && <p className="ops-muted ops-small">이날 기록 없음</p>}
      {layer === 'gold'
        ? goldGroups(stages).map(g => (
          <div key={g.name} className="ops-subgroup">
            <div className="ops-subgroup-head">
              <span>{g.name}</span>
              <span className="ops-muted">{fmtNum(g.items.reduce((a, c) => a + (c.handled ?? 0), 0))}건</span>
            </div>
            {g.items.map(s => <StageCard key={s.stage} s={s} onPick={onPick} />)}
          </div>
        ))
        : stages.map(s => <StageCard key={s.stage} s={s} onPick={onPick} />)}
    </div>
  )
}

const VERB: Record<string, string> = { bronze: '수집', photo: '저장 대상', silver: '확인', gold: '처리', rds: '확인' }

/** 기록 줄이 없는 단계 카드: failed = 실행 기록 없음, pending = 오늘 아직, unrecorded = 그때 버전은 기록을 못 남김 */
const MISSING: Record<string, { title: string; note: string }> = {
  failed: { title: '실행 기록 없음', note: '이날 이 단계가 돌지 않았거나 기록 전에 멈췄어요' },
  pending: { title: '아직 안 돎', note: '보통 04시 전에 끝나요' },
  unrecorded: { title: '기록 안 남김', note: '12-10 전 버전은 이 동기화의 운영 기록을 남기지 못했어요 (실패 아님)' },
}

function StageCard({ s, onPick }: { s: OpsDayCard; onPick: (stage: string) => void }) {
  const layer = stageLayer(s.stage)
  const r = s.result
  const split = layer === 'silver' || layer === 'rds'
  const verb = s.stage === 'photo' ? VERB.photo : VERB[layer]
  const dur = fmtSec(s.durationSec)
  if (s.missing) {
    const m = MISSING[s.status] ?? MISSING.failed
    return (
      <div className={`ops-scard ops-scard-${s.status === 'failed' ? 'failed' : 'pending'}`} title={stageLabel(s.stage)}>
        <span className="ops-scard-head">
          <b>{cardName(s.stage)}{techName(s.stage) && <span className="ops-small ops-muted ops-tech">{techName(s.stage)}</span>}</b>
          <span className={`ops-dot ops-dot-${s.status === 'failed' ? 'bad' : 'none'}`} aria-label={m.title} />
        </span>
        <span className={`ops-scard-num${s.status === 'failed' ? ' ops-bad' : ' ops-muted'}`}>{m.title}</span>
        <span className="ops-scard-note ops-muted">{m.note}</span>
      </div>
    )
  }
  return (
    <button type="button" className={`ops-scard ops-scard-${s.status}`} onClick={() => onPick(s.stage)} title={stageLabel(s.stage)}>
      <span className="ops-scard-head">
        <b>{cardName(s.stage)}{techName(s.stage) && <span className="ops-small ops-muted ops-tech">{techName(s.stage)}</span>}</b>
        <span className={`ops-dot ops-dot-${s.status === 'failed' ? 'bad' : s.status === 'warn' ? 'warn' : s.status === 'ok' ? 'ok' : 'none'}`} aria-label={s.status} />
      </span>
      <span className="ops-scard-num">{s.handled === null ? '—' : `${fmtNum(s.handled)}건 ${verb}`}</span>
      {split && (
        <span className="ops-scard-split">
          <span className="ops-c-new">신규 {r.new === null || r.new === undefined ? '—' : `+${fmtNum(r.new)}`}</span>
          <span className="ops-c-mod">수정 {fmtNum(r.updated)}</span>
          <span className="ops-c-del">빠짐 {r.removed === null || r.removed === undefined ? '—' : `−${fmtNum(r.removed)}`}</span>
        </span>
      )}
      <span className={`ops-scard-note${(r.failed ?? 0) > 0 ? ' ops-bad' : s.status === 'warn' ? ' ops-warn' : ''}`}>{note(s)}</span>
      <span className="ops-scard-end">종료 {fmtTime(s.finishedAt, false)}{dur ? ` · ${dur}` : ''}</span>
    </button>
  )
}

/** 결과 줄(큰 숫자 아래). 화살표 없이 '무엇이 어떻게 됐나'만 */
function note(s: OpsDayCard) {
  const r = s.result
  const layer = stageLayer(s.stage)
  const failed = r.failed ?? 0
  if (s.stage === 'bronze') {
    const parts = [r.duplicates ? `중복 ${fmtNum(r.duplicates)} 제외` : null, r.dropped ? `버린 항목 ${fmtNum(r.dropped)}` : null, failed ? `실패 ${fmtNum(failed)}` : null]
    return parts.filter(Boolean).join(' · ') || '전부 받음'
  }
  if (s.stage === 'photo') {
    const parts = [`저장 ${fmtNum(r.stored)}`, r.new !== null && r.new !== undefined ? `신규 ${fmtNum(r.new)}` : null,
      r.replaced ? `교체 ${fmtNum(r.replaced)}` : null, failed ? `실패 ${fmtNum(failed)}` : null]
    return parts.filter(Boolean).join(' · ')
  }
  if (layer === 'gold') return failed ? `성공 ${fmtNum(r.ok)} · 실패 ${fmtNum(failed)}` : '전부 성공'
  const parts = [`그대로 ${fmtNum(r.unchanged)}`]
  if (s.stage === 'silver_photo') parts.push(`보류 ${fmtNum(failed)}`)
  else if (failed) parts.push(`실패 ${fmtNum(failed)}`)
  if (s.stage === 'rds_photo_vector' && r.vectorChanged !== null && r.vectorChanged !== undefined) parts.push(`벡터 바뀜 ${fmtNum(r.vectorChanged)}`)
  return parts.join(' · ')
}

// ───────── 실패 원인 ─────────

function FailurePanel({ reasons, notes, onPick }: {
  reasons: OpsDayReason[]; notes: Record<string, { label: string; action: string | null }>; onPick: (r: OpsDayReason) => void
}) {
  const actionable = reasons.reduce((n, r) => n + r.actionable, 0)
  return (
    <section className={`ops-card${actionable > 0 ? ' ops-card-bad' : ''}`}>
      <div className="ops-panel-head">
        <h2 className={`ops-h2${actionable > 0 ? ' ops-bad' : ''}`}>이날 실패 {fmtNum(actionable)}건 · 원인별</h2>
        <span className="ops-muted ops-small">차단 건이 위로</span>
      </div>
      {reasons.length === 0 && <p className="ops-muted">기록된 실패가 없어요.</p>}
      <ul className="ops-fail-list">
        {reasons.map(r => {
          const tone: Tone = r.blocking > 0 ? 'bad' : r.actionable > 0 ? 'warn' : 'info'
          const n = notes[r.reasonCode]
          return (
            <li key={`${r.stage}:${r.reasonCode}`}>
              <button type="button" className={`ops-fail ops-fail-${tone}`} onClick={() => onPick(r)}>
                <span className="ops-fail-top">
                  <span className="ops-row">
                    <span className={`ops-pill ops-pill-${tone} ops-pill-sq`}>{tone === 'bad' ? '차단' : tone === 'warn' ? '경고' : '참고'}</span>
                    <b>{n?.label || r.reasonCode}</b>
                    <span className="ops-muted ops-small">{stageLabel(r.stage)} · <code>{r.reasonCode}</code></span>
                  </span>
                  <b className={`ops-fail-n ops-t-${tone}`}>{fmtNum(r.actionable)}건</b>
                </span>
                {n?.action && <span className="ops-small ops-ink2">{n.action}</span>}
                {(r.knownException > 0 || r.recovered > 0) && (
                  <span className="ops-small ops-muted">
                    전체 {fmtNum(r.count)}건 중{r.knownException > 0 ? ` 알려진 예외 ${r.knownException}` : ''}{r.recovered > 0 ? ` 재시도 성공 ${r.recovered}` : ''} 제외
                  </span>
                )}
              </button>
            </li>
          )
        })}
      </ul>
      <p className="ops-foot">누르면 아래에서 건별 → 증거(원문) → 공고 추적으로 내려가요.</p>
    </section>
  )
}

// ───────── 공고 증감 ─────────

function NoticePanel({ data }: { data: OpsDay }) {
  const n = data.notices
  return (
    <section className="ops-card">
      <div className="ops-panel-head">
        <h2 className="ops-h2">공고 증감</h2>
        <span className="ops-muted ops-small">RDS 보호 중 공고</span>
      </div>
      <div className="ops-notice-total">
        <span className="ops-muted">{fmtNum(n.prevActiveTotal)}</span>
        <span className="ops-muted">→</span>
        <strong>{fmtNum(n.activeTotal)}</strong>
        <Delta value={n.delta} />
      </div>
      <div className="ops-notice-grid">
        <div><span>신규</span><b className="ops-c-new">{n.new === null ? '—' : `+${fmtNum(n.new)}`}</b></div>
        <div><span>내용 변경</span><b className="ops-c-mod">{fmtNum(n.updated)}</b></div>
        <div><span>종료</span><b className="ops-c-del">{n.removed === null ? '—' : `−${fmtNum(n.removed)}`}</b></div>
      </div>
      <p className="ops-foot">
        앞 숫자 = {fmtDay(data.prevDate)} 마지막 반영 뒤, 뒤 숫자 = {fmtDay(data.date)} 마지막 반영 뒤 · 변경 없음 {fmtNum(n.unchanged)}건
        {n.silverClosed !== null && <><br />Silver 종료 판정 {fmtNum(n.silverClosed)}건(확인 + 추정) · RDS 의 &lsquo;종료&rsquo;는 서비스가 본 보호중 → 종료 전환만 셉니다</>}
      </p>
    </section>
  )
}

// ───────── 모델 표 ─────────

/** 'google/gemini-embedding-2 → gemini-embedding-2' 처럼 응답 모델이 요청 모델과 같은 이름이면 요청 모델 하나만 */
function modelName(pair: string) {
  const [req, res] = pair.split(' → ')
  if (!res || res === 'None' || res === req || req.endsWith(`/${res}`)) return req
  if (!req || req === 'None') return res
  return `${req} → ${res}`
}

function ModelTable({ rows }: { rows: OpsModelRow[] }) {
  const total = rows.reduce((a, r) => ({ handled: a.handled + (r.handled ?? 0), failed: a.failed + (r.failed ?? 0), cost: a.cost + (r.costUsd ?? 0), prevCost: a.prevCost + (r.prevCostUsd ?? 0) }),
    { handled: 0, failed: 0, cost: 0, prevCost: 0 })
  return (
    <section className="ops-card">
      <div className="ops-panel-head">
        <h2 className="ops-h2">모델별 처리 · 시간 · 비용</h2>
        <span className="ops-muted ops-small">전일 대비 = 전날 같은 작업의 처리 건수</span>
      </div>
      {rows.length === 0
        ? <p className="ops-muted">이날 Gold 모델 기록이 없어요.</p>
        : (
          <div className="ops-table-wrap">
            <table className="ops-table ops-model-table">
              <thead>
                <tr><th scope="col">작업</th><th scope="col">처리</th><th scope="col">실패</th><th scope="col">소요 (p50 / p95)</th><th scope="col">비용</th><th scope="col">종료</th><th scope="col">전일 대비</th></tr>
              </thead>
              {goldGroups(rows).map(g => (
              <tbody key={g.name}>
                <tr className="ops-group-row"><th scope="rowgroup" colSpan={7}>{g.name}</th></tr>
                {g.items.map(r => (
                  <tr key={r.stage} className={(r.failed ?? 0) > 0 || (r.missing && r.status === 'failed') ? 'is-bad' : ''}>
                    <th scope="row">
                      {cardName(r.stage)}
                      <span className="ops-small ops-muted ops-tech">{r.task}</span>
                      <span className="ops-small ops-block">{r.models.map(modelName).join(', ') || <span className="ops-muted">모델 기록 없음</span>}</span>
                      {r.versions.length > 0 && <span className="ops-small ops-muted ops-block">버전 {r.versions.join(', ')}</span>}
                    </th>
                    {r.missing
                      ? <td colSpan={6} className={r.status === 'failed' ? 'ops-bad ops-strong' : 'ops-muted'}>{(MISSING[r.status] ?? MISSING.failed).title}</td>
                      : <>
                    <td>{fmtNum(r.handled)}</td>
                    <td className={(r.failed ?? 0) > 0 ? 'ops-bad ops-strong' : 'ops-muted'}>{fmtNum(r.failed)}</td>
                    <td>{fmtMs(r.p50Ms)} / {fmtMs(r.p95Ms)}</td>
                    <td>{fmtUsd(r.costUsd)}</td>
                    <td>{fmtTime(r.finishedAt, false)}{r.durationSec !== null ? ` · ${fmtSec(r.durationSec)}` : ''}</td>
                    <td><Delta value={diff(r.handled, r.prevHandled)} /></td>
                      </>}
                  </tr>
                ))}
              </tbody>
              ))}
              <tfoot>
                <tr><th scope="row">합계</th><td>{fmtNum(total.handled)}</td><td className={total.failed ? 'ops-bad' : ''}>{fmtNum(total.failed)}</td><td>—</td><td>{fmtUsd(total.cost)}</td><td>—</td><td><Delta value={total.cost - total.prevCost} money /></td></tr>
              </tfoot>
            </table>
          </div>
        )}
    </section>
  )
}

export function ErrorCard({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="ops-card ops-notice ops-notice-bad" role="alert">
      <p>{message}</p>
      {onRetry && <button type="button" className="ops-btn ops-btn-ghost" onClick={onRetry}>다시 시도</button>}
    </div>
  )
}
