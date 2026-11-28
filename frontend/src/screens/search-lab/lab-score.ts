/**
 * 검색 실험실 점수 계산 (화면에서만). 서버(/lab/scores)는 후보마다 글·사진 유사도만 주고, 순위·결합·임계치는 여기서 계산한다.
 * 결합 방식은 fusion_rrf_zsum_v0.1_20261125.md 와 같다.
 *  RRF   점수 = w글/(60+글 순위) + w사진/(60+사진 순위). 벡터가 없으면 그 항은 0
 *  z합   점수 = w글·(글 유사도−평균)/표준편차 + w사진·(사진 유사도−평균)/표준편차. 벡터가 없으면 그 항은 0(평균)
 * 임계치는 '기준 유사도'에 건다: 글만=글 유사도, 사진만=사진 유사도, 결합=두 유사도의 가중 평균(있는 것만).
 */
export type LabRow = { id: string; text: number | null; image: number | null; slot: number | null; tag: TagStep | null }
export type TagStep = 'all' | 'some' | 'unknown' | 'other'
export type Stat = { mean: number; std: number }
export type MethodKey = 'text' | 'image' | 'rrf64' | 'rrf73' | 'z73' | 'z82'
export type Method = { key: MethodKey; label: string; kind: 'text' | 'image' | 'rrf' | 'z'; wText: number; wImage: number }

export const METHODS: Method[] = [
  { key: 'text', label: '글만', kind: 'text', wText: 1, wImage: 0 },
  { key: 'image', label: '사진만', kind: 'image', wText: 0, wImage: 1 },
  { key: 'rrf64', label: 'RRF 0.6:0.4', kind: 'rrf', wText: 0.6, wImage: 0.4 },
  { key: 'rrf73', label: 'RRF 0.7:0.3', kind: 'rrf', wText: 0.7, wImage: 0.3 },
  { key: 'z73', label: 'z합 0.7:0.3', kind: 'z', wText: 0.7, wImage: 0.3 },
  { key: 'z82', label: 'z합 0.8:0.2', kind: 'z', wText: 0.8, wImage: 0.2 },
]
export const TAG_RANK: Record<TagStep, number> = { all: 0, some: 1, unknown: 2, other: 3 }
const RRF_K = 60

export type Scored = LabRow & {
  textRank: number | null
  imageRank: number | null
  zText: number | null
  zImage: number | null
  score: number | null
  /** 임계치를 거는 값 */
  base: number | null
}

/** 높은 순 순위 (1부터). 값이 없으면 null */
export function ranks(rows: LabRow[], pick: (r: LabRow) => number | null) {
  const out = new Map<string, number>()
  rows.filter(r => pick(r) !== null).sort((a, b) => pick(b)! - pick(a)!).forEach((r, i) => out.set(r.id, i + 1))
  return out
}

export function stat(values: number[]): Stat {
  if (!values.length) return { mean: 0, std: 1 }
  const mean = values.reduce((n, v) => n + v, 0) / values.length
  const std = Math.sqrt(values.reduce((n, v) => n + (v - mean) ** 2, 0) / values.length) || 1
  return { mean, std }
}

export function baseSim(r: LabRow, m: Method) {
  if (m.kind === 'text') return r.text
  if (m.kind === 'image') return r.image
  const parts = [[r.text, m.wText], [r.image, m.wImage]].filter((p): p is [number, number] => p[0] !== null)
  if (!parts.length) return null
  return parts.reduce((n, [v, w]) => n + v * w, 0) / parts.reduce((n, [, w]) => n + w, 0)
}

/** 한 방법으로 점수를 매겨 높은 순으로. tagMode 'order' 는 서비스처럼 태그 단계 먼저, 'all' 은 모두 맞는 아이만 */
export function score(rows: LabRow[], m: Method, z: { text: Stat; image: Stat }, tagMode: 'order' | 'all' | 'off') {
  const tr = ranks(rows, r => r.text)
  const ir = ranks(rows, r => r.image)
  const list: Scored[] = rows
    .filter(r => tagMode !== 'all' || r.tag === null || r.tag === 'all')
    .map(r => {
      const zText = r.text === null ? null : (r.text - z.text.mean) / z.text.std
      const zImage = r.image === null ? null : (r.image - z.image.mean) / z.image.std
      const textRank = tr.get(r.id) ?? null
      const imageRank = ir.get(r.id) ?? null
      let s: number | null
      if (m.kind === 'text') s = r.text
      else if (m.kind === 'image') s = r.image
      else if (m.kind === 'rrf') s = (textRank ? m.wText / (RRF_K + textRank) : 0) + (imageRank ? m.wImage / (RRF_K + imageRank) : 0) || null
      else s = r.text === null && r.image === null ? null : m.wText * (zText ?? 0) + m.wImage * (zImage ?? 0)
      return { ...r, textRank, imageRank, zText, zImage, score: s, base: baseSim(r, m) }
    })
  const tagKey = (r: Scored) => (tagMode === 'order' && r.tag ? TAG_RANK[r.tag] : 0)
  return list.sort((a, b) => tagKey(a) - tagKey(b) || (b.score ?? -Infinity) - (a.score ?? -Infinity))
}

/** 임계치로 나눔: 기본 노출(≥t) · 더보기 구간(t−gap ≤ 값 < t) · 나머지. 순서는 점수 순 그대로 */
export function split(list: Scored[], threshold: number | null, gap: number) {
  if (threshold === null) return { pass: list, more: [] as Scored[], rest: [] as Scored[] }
  const pass: Scored[] = [], more: Scored[] = [], rest: Scored[] = []
  for (const r of list) {
    if (r.base !== null && r.base >= threshold) pass.push(r)
    else if (r.base !== null && r.base >= threshold - gap) more.push(r)
    else rest.push(r)
  }
  return { pass, more, rest }
}

/** 0.50~1.00 을 0.025 칸으로 센 분포 */
export function histogram(values: number[], from = 0.5, to = 1, step = 0.025) {
  const bins = Array.from({ length: Math.round((to - from) / step) }, (_, i) => ({ at: from + i * step, n: 0 }))
  for (const v of values) {
    const i = Math.floor((v - from) / step)
    if (i >= 0 && i < bins.length) bins[i].n++
  }
  return bins
}
