'use client'

import { useCallback, useEffect, useState } from 'react'
import { OpsError, opsApi } from '@/lib/ops-api'
import { OpsLogin } from './OpsLogin'
import { fmtDay, fmtTime, shiftDay } from './format'
import { OverviewTab } from './OverviewTab'
import { SchemaTab } from './SchemaTab'
import { TraceTab } from './TraceTab'
import { useOpsData } from './useOps'

type Tab = 'overview' | 'trace' | 'schema'
const TABS: [Tab, string][] = [['overview', '수집·처리 현황'], ['trace', '자연어·챗봇 추적'], ['schema', '스키마·흐름 ERD']]
type Auth = 'checking' | 'in' | 'out' | 'unavailable'
/** 어느 환경의 기록을 볼지는 화면이 고르지 않는다: 배포마다 자기 DB·DAG 기록만 본다(API 의 REBOM_OPS_ENV, 2026-12-11) */

const TAB_KEY = 'rebom-ops-tab'

function readPref<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const v = window.localStorage.getItem(key)
    return v && (allowed as readonly string[]).includes(v) ? (v as T) : fallback
  } catch {
    return fallback
  }
}

function writePref(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    /* 저장 못 해도 화면은 그대로 */
  }
}

/**
 * 운영 모니터링 화면. 2026-12-11 라이트 '모눈종이 레일'(시안 C): 왼쪽 레일에 탭·날짜·나가기, 오른쪽 본문.
 * 탭1 수집·처리 현황(날짜 기준, ◀ 날짜 ▶ 로 바꾸면 바로 다시 읽음), 탭2 자연어·챗봇 추적(새로고침 버튼만),
 * 탭3 스키마·흐름 ERD.
 */
export function OpsScreen() {
  const [auth, setAuth] = useState<Auth>('checking')
  const [unavailable, setUnavailable] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('overview')
  /** 고른 날짜(KST). null = 현황은 기록이 있는 가장 최근 날, 추적은 오늘 */
  const [date, setDate] = useState<string | null>(null)

  useEffect(() => {
    // 서버 렌더에는 localStorage 가 없어서, 마지막에 고른 탭은 처음 한 번만 브라우저에서 반영
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTab(readPref<Tab>(TAB_KEY, ['overview', 'trace', 'schema'], 'overview'))
    const ctl = new AbortController()
    opsApi.me(ctl.signal)
      .then(() => setAuth('in'))
      .catch(e => {
        if (ctl.signal.aborted) return
        if (e instanceof OpsError && e.status === 401) setAuth('out')
        else {
          setUnavailable(e instanceof OpsError ? e.message : String(e))
          setAuth('unavailable')
        }
      })
    return () => ctl.abort()
  }, [])

  const signedOut = useCallback(() => setAuth('out'), [])
  const day = useOpsData(auth === 'in' && tab === 'overview' ? s => opsApi.day(date, s) : null, [auth, date, tab], signedOut)
  // 추적은 실시간으로 쌓이는 기록이라 탭에 들어올 때와 새로고침 버튼을 누를 때만 읽는다(자동 폴링 없음)
  const trace = useOpsData(auth === 'in' && tab === 'trace' ? s => opsApi.trace(date, s) : null, [auth, date, tab], signedOut)
  const shown = tab === 'overview' ? day.data?.date ?? date : tab === 'trace' ? trace.data?.date ?? date : null
  const today = (tab === 'overview' ? day.data?.today : trace.data?.today) ?? null

  const logout = async () => {
    await opsApi.logout().catch(() => undefined)
    setAuth('out')
  }

  const chooseTab = (t: Tab) => { setTab(t); writePref(TAB_KEY, t) }

  const label = TABS.find(([t]) => t === tab)?.[1] ?? ''
  const headline = tab === 'schema' ? '문서 스키마와 실제 표를 견줘요' : shown ? `${fmtDay(shown)} 기록이에요` : '기록을 불러오는 중이에요'

  if (auth !== 'in') {
    return (
      <div className="ops ops-gate">
        <div className="ops-brand">RE:BOM / OPS</div>
        {auth === 'checking' && <p className="ops-muted ops-pad">확인하는 중…</p>}
        {auth === 'unavailable' && (
          <div className="ops-card ops-notice ops-notice-bad">
            <strong>운영 화면을 열 수 없어요.</strong>
            <p>{unavailable}</p>
            <p className="ops-muted">API 가 db 모드이고 Secret rebom-ops(비밀번호 해시·서명 키)가 있어야 열립니다 (infra/k8s/web/README.md).</p>
          </div>
        )}
        {auth === 'out' && <OpsLogin onDone={() => setAuth('in')} />}
      </div>
    )
  }

  return (
    <div className="ops ops-frame">
      <aside className="ops-rail">
        <div className="ops-brand">RE:BOM / OPS</div>
        <nav className="ops-nav" aria-label="운영 화면 탭">
          {TABS.map(([t, text]) => (
            <button key={t} type="button" aria-pressed={tab === t} className={tab === t ? 'is-on' : ''} onClick={() => chooseTab(t)}>
              <span className="ops-mark" aria-hidden="true" />{text}
            </button>
          ))}
        </nav>
        <div className="ops-rail-foot">
          {tab !== 'schema' && (
            <>
              <span className="ops-label">DATE (KST)</span>
              <span className="ops-datepick">
                <button type="button" aria-label="이전 날" disabled={!shown} onClick={() => shown && setDate(shiftDay(shown, -1))}>◀</button>
                <b>{fmtDay(shown)}</b>
                <button type="button" aria-label="다음 날" disabled={!shown || (today !== null && shown >= today)} onClick={() => shown && setDate(shiftDay(shown, 1))}>▶</button>
              </span>
            </>
          )}
          {tab === 'trace' && (
            <>
              <span className="ops-small ops-muted">마지막 갱신 <b className="ops-ink">{trace.data ? fmtTime(trace.data.readAt, false) : '—'}</b></span>
              <button type="button" className="ops-btn ops-btn-primary" onClick={trace.reload} disabled={trace.loading}>{trace.loading ? '읽는 중…' : '↻ 새로고침'}</button>
            </>
          )}
          <button type="button" className="ops-btn" onClick={logout}>나가기</button>
        </div>
      </aside>

      <main className="ops-main">
        <header className="ops-head">
          <div className="ops-eyebrow">{label}<span className="ops-cursor" aria-hidden="true" /></div>
          <h1>{headline}</h1>
        </header>
        <div className="ops-body">
          {tab === 'overview' && <OverviewTab day={day} onUnauthorized={signedOut} />}
          {tab === 'trace' && <TraceTab trace={trace} onUnauthorized={signedOut} />}
          {tab === 'schema' && <SchemaTab onUnauthorized={signedOut} />}
        </div>
      </main>
    </div>
  )
}
