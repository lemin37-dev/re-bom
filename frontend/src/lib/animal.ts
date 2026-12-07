import type { Animal } from '@/types/animal'

/** 'YYYYMMDD' → Date (현지 자정) */
export function parseYmd(ymd: string | null | undefined) {
  if (!ymd || !/^\d{8}$/.test(ymd)) return null
  return new Date(Number(ymd.slice(0, 4)), Number(ymd.slice(4, 6)) - 1, Number(ymd.slice(6, 8)))
}

function startOfToday() {
  const d = new Date()
  return new Date(d.getFullYear(), d.getMonth(), d.getDate())
}

const DAY = 24 * 60 * 60 * 1000

/** 공고 종료일까지 남은 날 (오늘이 종료일이면 0, 지났으면 음수) */
export function daysUntilNoticeEnd(a: Animal) {
  const end = parseYmd(a.noticeEnd)
  return end ? Math.round((end.getTime() - startOfToday().getTime()) / DAY) : null
}

/** 보호 중이고 공고 기간이 끝나 입양 상담을 할 수 있는 상태 */
export function isAvailable(a: Animal) {
  const left = daysUntilNoticeEnd(a)
  return a.protectedNow && (left === null || left < 0)
}

/** 'MM.DD' */
export function shortDate(ymd: string | null | undefined) {
  const d = parseYmd(ymd)
  return d ? `${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}` : '-'
}

export function noticePeriod(a: Animal) {
  return `${shortDate(a.noticeStart)} ~ ${shortDate(a.noticeEnd)}`
}

export function statusLabel(a: Animal) {
  if (!a.protectedNow) return a.state || '공고 종료'
  if (isAvailable(a)) return '입양 가능'
  return `공고 중 D-${daysUntilNoticeEnd(a)}`
}

export function availabilityLabel(a: Animal) {
  if (!a.protectedNow) return '보호가 끝난 공고예요'
  if (isAvailable(a)) return '지금 입양 상담 가능'
  const end = parseYmd(a.noticeEnd)!
  const next = new Date(end.getTime() + DAY)
  return `${next.getMonth() + 1}월 ${next.getDate()}일부터 입양 가능`
}

/** 구조일 → 공고 종료까지 중 오늘의 위치 (0~100) */
export function noticeProgress(a: Animal) {
  const start = parseYmd(a.happenDate) ?? parseYmd(a.noticeStart)
  const end = parseYmd(a.noticeEnd)
  if (!start || !end || end <= start) return 100
  const ratio = (startOfToday().getTime() - start.getTime()) / (end.getTime() - start.getTime())
  return Math.max(0, Math.min(100, Math.round(ratio * 100)))
}

/** 공고 문장에서 성격·생활 태그 추출 (태깅 모델이 붙기 전 단순 단어 규칙) */
export function behaviorTags(a: Animal) {
  const text = `${a.quote} ${a.sociality ?? ''}`
  const rules: [RegExp, string][] = [
    [/사람.*(따르|좋아)|친화|애교/, '사람을 잘 따름'],
    [/온순|순함|순하/, '온순함'],
    [/얌전|차분/, '차분함'],
    [/활발|에너지/, '활발함'],
    [/산책/, '산책 좋아함'],
    [/짖음.*(적|없)/, '짖음 적음'],
    [/배변/, '배변 관련 기록'],
    [/잘 지냄|합사/, '다른 동물과 잘 지냄'],
    [/겁|경계|예민|입질/, '낯선 환경에 조심스러움'],
  ]
  return rules.filter(([re]) => re.test(text)).map(([, tag]) => tag)
}

/** 몸무게와 크기를 함께: '16.1kg(중형)'. 크기는 검색 API size 값만 씀 (화면에서 계산하지 않음) */
export function weightSizeLabel(a: Animal) {
  return a.size ? `${a.weightLabel}(${a.size})` : a.weightLabel
}

/** 카드·상세 제목. 나이는 쓰지 않음 (출생 연도는 아래 요약 줄에) */
export function animalTitle(a: Animal) {
  return `${a.kind} · ${a.gender}`
}

/** 카드·상세 요약 줄: '2022년생 · 16.1kg(중형) · 흰색 · 중성화 안 함'. 출생 연도가 없으면 뺌 */
export function animalMeta(a: Animal) {
  return [a.birthYear ? `${a.birthYear}년생` : null, weightSizeLabel(a), a.color, a.care].filter(Boolean).join(' · ')
}

/** 카드 요약 줄: 출생 연도 · 몸무게. 크기·털색·성별·중성화는 조건 칩(FilterChips)으로 따로 보임 */
export function cardMeta(a: Animal) {
  return [a.birthYear ? `${a.birthYear}년생` : null, a.weightLabel].filter(Boolean).join(' · ')
}

/**
 * 카드에 보일 한 줄 소개: 카드 글(A4)에서 털색과 성격만 골라 씁니다.
 * 생김새는 사진으로, 특징(건강·목줄 등)은 상세에서, 크기는 조건 칩으로 보이므로 카드 글에서는 뺍니다.
 * 카드 글이 없으면(고양이 등) 원문 specialMark 를 그대로 씁니다.
 */
export function cardIntro(a: Animal): { text: string; source: 'card' | 'quote' } | null {
  if (a.intro) {
    const color = a.intro.match(/(?:^|\.\s*)털색\s*:?\s*([^.]+)\./)?.[1]?.trim()
    const traits = a.intro.match(/(?:^|\.\s*)성격\s*:\s*([^.]+)\./)?.[1]?.trim()
    const parts = [color && `털색 ${color}`, traits && `성격 ${traits}`].filter(Boolean)
    if (parts.length) return { text: parts.join(' · '), source: 'card' }
  }
  // 원문이 '.' 같은 기호뿐이면 소개 줄을 비운다
  const quote = a.quote?.trim()
  return quote && /[\p{L}\p{N}]/u.test(quote) ? { text: quote, source: 'quote' } : null
}

export type FilterChip = { key: 'size' | 'color' | 'gender' | 'neuter'; label: string; value: string }

/** 검색 조건(필터)과 같은 묶음으로 보여 줄 칩: 크기 · 털색 계열 · 성별 · 중성화. value 는 조건 창의 값과 같음 */
export function filterChips(a: Animal): FilterChip[] {
  const chips: FilterChip[] = []
  if (a.size) chips.push({ key: 'size', label: `${a.size}`, value: a.size })
  for (const g of a.colorGroups) {
    const name = g.replace('계열', '')
    chips.push({ key: 'color', label: g === '기타' ? '기타 털색' : `${name} 계열`, value: name })
  }
  if (a.gender === '수컷' || a.gender === '암컷') chips.push({ key: 'gender', label: a.gender, value: a.gender })
  if (a.neutered === 'Y') chips.push({ key: 'neuter', label: '중성화 함', value: '중성화 함' })
  if (a.neutered === 'N') chips.push({ key: 'neuter', label: '중성화 안 함', value: '중성화 안 함' })
  return chips
}

/**
 * 상세의 '이 아이 이야기': 카드 글(A4)을 [항목, 내용] 줄로. 털색·크기는 사진 옆 필수 정보에 있어 뺍니다.
 * 예: '털색 흰색. 성격: 순함. 특징: 목테 착용. 크기: 대형견.' → [['성격', '순함'], ['특징', '목테 착용']]
 */
export function introLines(intro: string): [string, string][] {
  return intro.split(/\.\s+|\.$/).map(s => s.trim()).filter(Boolean)
    .map(s => s.match(/^([^:]{1,6}):\s*(.+)$/))
    .filter((m): m is RegExpMatchArray => !!m && !['털색', '크기'].includes(m[1].trim()))
    .map(m => [m[1].trim(), m[2].trim()])
}
