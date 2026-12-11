import type { ErdTable } from '@/types/ops'

const KST = 'Asia/Seoul'

export function fmtNum(n: number | null | undefined) {
  return n === null || n === undefined ? '—' : n.toLocaleString('ko-KR')
}

/** ISO 시각 → "11/27 12:03" (KST) */
export function fmtTime(iso: string | null | undefined, withDate = true) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const opts: Intl.DateTimeFormatOptions = { timeZone: KST, hour: '2-digit', minute: '2-digit', hour12: false }
  if (withDate) Object.assign(opts, { month: 'numeric', day: 'numeric' })
  return new Intl.DateTimeFormat('ko-KR', opts).format(d)
}

export function fmtDuration(start: string | null, end: string | null) {
  if (!start || !end) return null
  const s = (new Date(end).getTime() - new Date(start).getTime()) / 1000
  if (!Number.isFinite(s) || s < 0) return null
  if (s < 90) return `${Math.round(s)}초`
  if (s < 5400) return `${Math.round(s / 60)}분`
  return `${(s / 3600).toFixed(1)}시간`
}

export const STAGE_LABELS: Record<string, string> = {
  bronze: '수집 (Bronze)',
  photo: '사진 받기',
  silver_notice: '공고 정제 (Silver)',
  silver_photo: '사진 정제',
  silver_publish: 'Silver 발행',
}

export function stageLabel(stage: string) {
  if (STAGE_LABELS[stage]) return STAGE_LABELS[stage]
  if (stage.startsWith('gold_')) return `모델 ${CARD_NAMES[stage] ?? stage.slice(5)}`
  if (stage.startsWith('rds_')) return `RDS ${CARD_NAMES[stage] ?? `반영 ${stage.slice(4)}`}`
  return stage
}

export function stageLayer(stage: string): 'bronze' | 'silver' | 'gold' | 'rds' {
  if (stage === 'bronze' || stage === 'photo') return 'bronze'
  if (stage.startsWith('silver')) return 'silver'
  if (stage.startsWith('gold')) return 'gold'
  return 'rds'
}

export const STATUS_LABELS: Record<string, string> = { ok: '정상', warn: '주의', failed: '실패', skipped: '건너뜀' }

/**
 * 원인 코드·단계의 설명은 DBML Enum(ops_reason_code, ops_stage)의 note 를 그대로 쓴다.
 * '설명 · 조치' 형식이면 둘로 나눈다. ERD 를 못 받으면 코드만 보인다.
 */
export function enumNotes(tables: ErdTable[] | undefined, table: string, column: string) {
  const col = tables?.find(t => t.table === table)?.columns.find(c => c.name === column)
  const out: Record<string, { label: string; action: string | null }> = {}
  for (const v of col?.values ?? []) {
    const note = v.note ?? ''
    const i = note.lastIndexOf(' · ')
    out[v.value] = i > 0 ? { label: note.slice(0, i), action: note.slice(i + 3) } : { label: note, action: null }
  }
  return out
}

export function shortHash(h: string | null | undefined) {
  return h ? h.slice(0, 10) : '—'
}

// ── 2026-12-09 재설계: 날짜·비용·소요 ──

const WEEKDAY = ['일', '월', '화', '수', '목', '금', '토']

/** '2026-12-08' → '12-08 (화)' */
export function fmtDay(day: string | null | undefined) {
  if (!day) return '—'
  const d = new Date(`${day}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return day
  return `${day.slice(5)} (${WEEKDAY[d.getUTCDay()]})`
}

/** '2026-12-08' 에서 n 일 옮긴 날 */
export function shiftDay(day: string, n: number) {
  const d = new Date(`${day}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

export function fmtUsd(n: number | null | undefined, digits = 2) {
  return n === null || n === undefined ? '—' : `$${n.toFixed(digits)}`
}

export function fmtMs(ms: number | null | undefined) {
  if (ms === null || ms === undefined) return '—'
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}초`
}

export function fmtSec(s: number | null | undefined) {
  if (s === null || s === undefined) return null
  if (s < 90) return `${Math.round(s)}초`
  if (s < 5400) return `${Math.round(s / 60)}분`
  return `${(s / 3600).toFixed(1)}시간`
}

/** 전일 대비 부호 붙은 차이. 둘 중 하나가 없으면 null */
export function diff(now: number | null | undefined, prev: number | null | undefined) {
  return now === null || now === undefined || prev === null || prev === undefined ? null : now - prev
}

/** 카드 제목 (영역 안이라 짧게) */
export const CARD_NAMES: Record<string, string> = {
  bronze: '수집',
  photo: '사진 다운로드',
  silver_notice: '공고 정제',
  silver_photo: '사진 처리',
  // 이름보다 하는 일로 (12-09 lemin). 원래 이름은 카드·표에 작게 함께 보인다(techName)
  gold_image_embedding: '사진 검색 벡터',
  gold_text_embedding: '글 검색 벡터',
  gold_text_card: '글 카드 한 줄 요약',
  gold_photo_trait: '강아지 외형 태깅',
  gold_photo_cat_trait: '고양이 외형 태깅',
  gold_photo_breed: '믹스견 닮은 품종 태깅',
  gold_text_personality: '특이사항 성격 태깅',
  gold_text_health: '특이사항 건강 태깅',
  rds_notice_status: '공고·상태 반영',
  rds_photo_vector: '사진·사진 벡터 반영',
  rds_tag: '태그 반영',
  rds_text_vector: '글 벡터·카드 반영',
}

export function cardName(stage: string) {
  return CARD_NAMES[stage] ?? (stage.startsWith('gold_') ? stage.slice(5) : stage)
}

/** Gold·RDS 단계의 원래 이름(작업·경로 이름). 하는 일 이름 아래 작게 보인다. 없으면 null */
export function techName(stage: string) {
  if (!CARD_NAMES[stage]) return null
  if (stage.startsWith('gold_')) return stage.slice(5)
  if (stage.startsWith('rds_')) return stage.slice(4)
  return null
}

/** Gold 작업을 목적별로 묶는다 (12-09 lemin: 작업이 많아 목적끼리). 표에 없는 작업은 '기타' */
export const GOLD_GROUPS: [string, string[]][] = [
  ['검색 벡터', ['gold_image_embedding', 'gold_text_embedding']],
  ['사진 태깅', ['gold_photo_trait', 'gold_photo_cat_trait', 'gold_photo_breed']],
  ['글 태깅·요약', ['gold_text_personality', 'gold_text_health', 'gold_text_card']],
]

/** 묶음 색 키 (ops.css .ops-grp-<key>): 검색 벡터 청록, 사진 태깅 보라, 글 태깅·요약 주황, 기타 회색 */
const GROUP_KEYS = ['vector', 'photo', 'text']

export function goldGroups<T extends { stage: string }>(items: T[]): { name: string; key: string; items: T[] }[] {
  const order = new Map(GOLD_GROUPS.flatMap(([, stages], g) => stages.map((st, i) => [st, [g, i]] as const)))
  const groups = GOLD_GROUPS.map(([name], g) => ({ name, key: GROUP_KEYS[g] ?? 'etc', items: [] as T[] }))
  const rest: T[] = []
  for (const it of items) {
    const at = order.get(it.stage)
    if (at) groups[at[0]].items.push(it)
    else rest.push(it)
  }
  for (const g of groups) g.items.sort((a, b) => (order.get(a.stage)?.[1] ?? 0) - (order.get(b.stage)?.[1] ?? 0))
  return [...groups, { name: '기타', key: 'etc', items: rest }].filter(g => g.items.length > 0)
}
