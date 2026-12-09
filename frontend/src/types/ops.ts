// 운영 모니터링 화면(/ops) API 응답 모양 (src/rebom/serving/ops_api.py, docs/data_contract.md 16.4)

export type OpsEnv = 'test' | 'prod'
export type StageStatus = 'ok' | 'warn' | 'failed' | 'skipped' | string

export type OpsStage = {
  stage: string
  status: StageStatus
  runId: string | null
  publishId: string | null
  goldRunId: string | null
  startedAt: string | null
  finishedAt: string | null
  inputCount: number | null
  outputCount: number | null
  failedCount: number | null
  stats: Record<string, unknown>
  codeVersion: string | null
}

export type OpsReasonCount = {
  stage: string
  reasonCode: string
  count: number
  blocking: number
  /** 정보(count_mismatch·dropped_row, evidence.info) */
  info: number
  /** 재시도로 결국 받아낸 건 */
  recovered: number
  /** 실제로 봐야 할 건 = count - info - recovered */
  actionable: number
}

export type OpsCollection = {
  status: 'ok' | 'aborted' | 'not_run'
  today: string
  lastRunId: string | null
  lastRunAt: string | null
  lastRunStatus: string | null
  warn: boolean
  lastSuccessRunId: string | null
  lastSuccessAt: string | null
}

export type OpsOverview = {
  env: OpsEnv
  collection: OpsCollection
  /** "오늘" = 마지막 수집일 */
  date: string | null
  runId: string | null
  cards: {
    received: number | null
    inserted: number | null
    updated: number | null
    transitions: Record<string, number>
    collectFailures: number
    cleanBlocking: number
    modelFailures: number
    syncFailures: number
  }
  stages: OpsStage[]
  reasons: OpsReasonCount[]
}


export type OpsFailure = {
  id: number | null
  runId: string | null
  publishId: string | null
  stage: string
  subjectType: string
  subjectKey: string
  reasonCode: string
  message: string | null
  attempts: number | null
  blocking: boolean
  info: boolean
  recovered: boolean
  /** 보류(reprocess_hold)만: 이 실행까지 보류가 기록된 날 수, 처음 기록된 날(YYYYMMDD) */
  heldDays?: number | null
  heldSince?: string | null
  evidence: Record<string, unknown>
  evidenceRef: string | null
  observedAt: string | null
}
export type OpsFailures = { env: OpsEnv; runId: string; total: number; items: OpsFailure[] }

export type OpsAnimal = {
  env: OpsEnv
  desertionNo: string
  /** RDS service_notice 한 행 (없으면 서비스에 없음) */
  service: Record<string, string | number | null> | null
  failures: OpsFailure[]
}

// ── 탭2: 문서(DBML) 흐름 ERD ──
export type ErdValue = { value: string; note: string | null }
export type ErdColumn = {
  name: string
  type: string
  note: string | null
  example: string | null
  pk: boolean
  notNull: boolean
  /** 값이 정해진 칼럼(Enum)의 값 목록 */
  values: ErdValue[] | null
}
export type ErdTable = { table: string; layer: string; group: string | null; source: string; note: string | null; columns: ErdColumn[] }
export type ErdGroup = { group: string; layer: string; color: string | null; note: string | null }
export type ErdEnd = { table: string; columns: string[] }
export type ErdRef = {
  from: ErdEnd
  to: ErdEnd
  /** link = 같은 값으로 잇는 처리 연결(Iceberg·S3), fk = RDS 실제 외래키 */
  kind: 'link' | 'fk'
  key: string
  how: string | null
  color: string | null
}
export type OpsErd = { layers: string[]; groups: ErdGroup[]; tables: ErdTable[]; refs: ErdRef[] }

// ── 탭2: 문서 vs 실제 ──
export type OpsSchemaTable = {
  table: string
  layer: string
  source: string
  docColumns: number
  docFingerprint: string
  /** true = 실제 값을 봄, false = 아직 관측 없음, null = 관측 대상 아님(Bronze 파일) */
  observed: boolean | null
  physicalName?: string | null
  schemaId?: number | null
  fingerprint?: string
  versions?: number | null
  observedAt?: string | null
  missingInReal?: string[]
  extraInReal?: string[]
  matches: boolean
}
export type OpsMigration = {
  filename: string
  applied: boolean
  shaMatches: boolean | null
  appliedAt: string | null
  appliedBy: string | null
  how: string | null
}
export type OpsSchema = {
  env: OpsEnv
  rdsVersion: string | null
  tables: OpsSchemaTable[]
  migrations: OpsMigration[]
  pendingMigrations: string[]
}

// ── 현황 탭: 날짜 기준 (GET /ops/day, 2026-12-09 재설계) ──
/** 결과 줄. 단계마다 키가 다르고, 기록이 없는 값은 null('—') */
export type OpsCardResult = {
  new?: number | null
  updated?: number | null
  removed?: number | null
  unchanged?: number | null
  changed?: number | null
  failed?: number | null
  ok?: number | null
  received?: number | null
  duplicates?: number | null
  dropped?: number | null
  stored?: number | null
  replaced?: number | null
  retry?: number | null
  applied?: number | null
  vectorChanged?: number | null
}
export type OpsDayCard = {
  stage: string
  status: StageStatus
  /** 그날 기록은 있는데 이 단계 줄이 없음 (status failed, 오늘 06시 전이면 pending) */
  missing?: boolean
  /** 이 단계가 다룬 건수 (카드의 큰 숫자) */
  handled: number | null
  result: OpsCardResult
  finishedAt: string | null
  durationSec: number | null
  runIds: string[]
  calls: number | null
  costUsd: number | null
  p50Ms: number | null
  p95Ms: number | null
  models: Record<string, number>
  prevHandled: number | null
  activeTotal?: number
}
export type SilverBadge = { state: 'published' | 'rds_behind' | 'blocked' | 'pending' | 'none'; publishSeq: number | null }
export type OpsDayReason = OpsReasonCount & { runIds: string[] }
export type OpsDayKpis = {
  failures: number
  blocking: number
  activeNotices: number | null
  modelHandled: number | null
  modelFailed: number | null
  costUsd: number | null
  /** 있어야 하는데 실행 기록이 없는 단계 수 (전날 KPI 에는 없음) */
  missingStages?: number
}
export type OpsModelRow = {
  stage: string
  missing: boolean
  task: string
  /** 'requested_model → response_model' */
  models: string[]
  /** Gold 결과 버전 (임베딩 version, 태깅 versions) */
  versions: string[]
  handled: number | null
  failed: number | null
  calls: number | null
  p50Ms: number | null
  p95Ms: number | null
  costUsd: number | null
  finishedAt: string | null
  durationSec: number | null
  status: StageStatus
  prevHandled: number | null
  prevCostUsd: number | null
}
export type OpsDay = {
  env: OpsEnv
  today: string
  date: string
  prevDate: string
  runIds: string[]
  kpis: OpsDayKpis
  prevKpis: OpsDayKpis
  layers: {
    bronze: { stages: OpsDayCard[] }
    silver: { stages: OpsDayCard[]; badge: SilverBadge }
    gold: { stages: OpsDayCard[] }
    rds: { stages: OpsDayCard[] }
  }
  reasons: OpsDayReason[]
  models: OpsModelRow[]
  notices: {
    new: number | null
    updated: number | null
    removed: number | null
    unchanged: number | null
    activeTotal: number | null
    prevActiveTotal: number | null
    delta: number | null
    silverNew: number | null
    silverClosed: number | null
  }
}
export type OpsDays = { env: OpsEnv; today: string; days: string[] }

// ── 자연어·챗봇 추적 탭 (GET /ops/trace) ──
export type TraceKind = 'chat' | 'rewrite'
export type TraceSeverity = 'urgent' | 'check' | 'judge'
export type TraceItem = {
  kind: TraceKind
  id: string
  at: string | null
  text: string
  tab: string | null
  /** 챗봇은 의도(search·explain…), Rewrite 는 model·fallback */
  outcome: string
  fallbackReason: string | null
  problems: string[]
  severity: TraceSeverity | null
  latencyMs: number | null
  costUsd: number | null
  conditions: Record<string, unknown>
  restText: string
}
export type TraceTodo = {
  code: string
  severity: TraceSeverity
  label: string
  count: number
  kinds: TraceKind[]
  samples: { kind: TraceKind; id: string; at: string | null; text: string }[]
}
export type OpsTrace = {
  date: string
  today: string
  readAt: string
  ready: { chat: boolean; rewrite: boolean }
  kpis: {
    chatTurns: number
    rewrites: number
    sessions: number
    fallbacks: number
    fallbackRate: number | null
    security: number
    llmCalls: number
    llmErrors: number
    costUsd: number | null
    p95LatencyMs: number | null
  }
  todos: TraceTodo[]
  items: TraceItem[]
  total: number
}
export type TraceStep = {
  name: string
  status: 'ok' | 'warn' | 'error' | 'skip'
  detail: Record<string, unknown>
  llm: Record<string, unknown> | null
}
export type OpsTraceDetail = {
  kind: TraceKind
  id: string
  at: string | null
  problems: string[]
  problemLabels: string[]
  severity: TraceSeverity | null
  costUsd: number | null
  steps: TraceStep[]
}
