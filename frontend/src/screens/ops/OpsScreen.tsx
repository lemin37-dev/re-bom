'use client'

import { useCallback, useEffect, useState } from 'react'
import { OpsError, opsApi } from '@/lib/ops-api'
import type { OpsEnv } from '@/types/ops'
import { OpsLogin } from './OpsLogin'
import { fmtDay, fmtTime, shiftDay } from './format'
import { OverviewTab } from './OverviewTab'
import { SchemaTab } from './SchemaTab'
import { TraceTab } from './TraceTab'
import { useOpsData } from './useOps'

type Tab = 'overview' | 'trace' | 'schema'
const TABS: [Tab, string][] = [['overview', '수집·처리 현황'], ['trace', '자연어·챗봇 추적'], ['schema', '스키마·흐름 ERD']]
type Auth = 'checking' | 'in' | 'out' | 'unavailable'

const ENV_KEY = 'rebom-ops-env'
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
 * 운영 모니터링 화면 (2026-12-09 재설계). 비밀번호로 들어오면 세 탭을 같은 다크 카드 디자인으로 보인다.
 * 탭1 수집·처리 현황(날짜 기준, ◀ 날짜 ▶ 로 바꾸면 바로 다시 읽음), 탭2 자연어·챗봇 추적(새로고침 버튼만),
 * 탭3 스키마·흐름 ERD.
 */
export function OpsScreen() {
  const [auth, setAuth] = useState<Auth>('checking')
  const [unavailable, setUnavailable] = useState<string | null>(null)
  const [env, setEnv] = useState<OpsEnv>('test')
  const [tab, setTab] = useState<Tab>('overview')
  /** 고른 날짜(KST). null = 현황은 기록이 있는 가장 최근 날, 추적은 오늘 */
  const [date, setDate] = useState<string | null>(null)

  useEffect(() => {
    // 서버 렌더에는 localStorage 가 없어서, 마지막에 고른 환경·탭은 처음 한 번만 브라우저에서 반영
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setEnv(readPref<OpsEnv>(ENV_KEY, ['test', 'prod'], 'test'))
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
  const day = useOpsData(auth === 'in' && tab === 'overview' ? s => opsApi.day(env, date, s) : null, [auth, env, date, tab], signedOut)
  // 추적은 실시간으로 쌓이는 기록이라 탭에 들어올 때와 새로고침 버튼을 누를 때만 읽는다(자동 폴링 없음)
  const trace = useOpsData(auth === 'in' && tab === 'trace' ? s => opsApi.trace(date, s) : null, [auth, date, tab], signedOut)
  const shown = tab === 'overview' ? day.data?.date ?? date : tab === 'trace' ? trace.data?.date ?? date : null
  const today = (tab === 'overview' ? day.data?.today : trace.data?.today) ?? null

  const logout = async () => {
    await opsApi.logout().catch(() => undefined)
    setAuth('out')
  }

  const chooseEnv = (e: OpsEnv) => { setEnv(e); writePref(ENV_KEY, e) }
  const chooseTab = (t: Tab) => { setTab(t); writePref(TAB_KEY, t) }

  return (
    <div className="ops">
      <header className="ops-top">
        <div className="ops-top-left">
          {auth === 'in' && (
            <nav className="ops-tabs" aria-label="운영 화면 탭">
              {TABS.map(([t, text]) => (
                <button key={t} type="button" aria-pressed={tab === t} className={tab === t ? 'is-on' : ''} onClick={() => chooseTab(t)}>{text}</button>
              ))}
            </nav>
          )}
          <h1>Re:봄 운영 현황</h1>
        </div>
        {auth === 'in' && (
          <div className="ops-top-meta">
            {tab !== 'schema' && (
              <span className="ops-datepick">
                <button type="button" aria-label="이전 날" disabled={!shown} onClick={() => shown && setDate(shiftDay(shown, -1))}>◀</button>
                <b>{fmtDay(shown)}</b>
                <button type="button" aria-label="다음 날" disabled={!shown || (today !== null && shown >= today)} onClick={() => shown && setDate(shiftDay(shown, 1))}>▶</button>
              </span>
            )}
            {tab === 'trace' && (
              <>
                <span className="ops-small">마지막 갱신 <b className="ops-ink">{trace.data ? fmtTime(trace.data.readAt, false) : '—'}</b></span>
                <button type="button" className="ops-btn ops-btn-primary" onClick={trace.reload} disabled={trace.loading}>{trace.loading ? '읽는 중…' : '↻ 새로고침'}</button>
              </>
            )}
            {tab !== 'trace' && (
              <span className="ops-seg-group" role="group" aria-label="환경">
                {(['test', 'prod'] as OpsEnv[]).map(e => (
                  <button key={e} type="button" className={`ops-seg${env === e ? ' is-on' : ''}`} aria-pressed={env === e} onClick={() => chooseEnv(e)}>{e}</button>
                ))}
              </span>
            )}
            <button type="button" className="ops-btn ops-btn-ghost" onClick={logout}>나가기</button>
          </div>
        )}
      </header>

      {auth === 'checking' && <p className="ops-muted ops-pad">확인하는 중…</p>}
      {auth === 'unavailable' && (
        <div className="ops-card ops-notice ops-notice-bad">
          <strong>운영 화면을 열 수 없어요.</strong>
          <p>{unavailable}</p>
          <p className="ops-muted">API 가 db 모드이고 Secret rebom-ops(비밀번호 해시·서명 키)가 있어야 열립니다 (infra/k8s/web/README.md).</p>
        </div>
      )}
      {auth === 'out' && <OpsLogin onDone={() => setAuth('in')} />}

      {auth === 'in' && (
        <>
          {tab === 'overview' && <OverviewTab env={env} day={day} onUnauthorized={signedOut} />}
          {tab === 'trace' && <TraceTab trace={trace} onUnauthorized={signedOut} />}
          {tab === 'schema' && <SchemaTab env={env} onUnauthorized={signedOut} />}
        </>
      )}
    </div>
  )
}
