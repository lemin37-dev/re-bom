'use client'

import { useTagCatalogs } from '@/hooks/useTagCatalog'
import { useSearch } from '@/providers/SearchProvider'
import type { PhotoTag, TagMatch } from '@/types/tags'

/** 해시태그 글: 띄어쓰기를 빼서 '#날카로운눈매' 처럼 */
export function hashtag(label: string) {
  return `#${label.replace(/\s/g, '')}`
}

/**
 * 공고 카드의 사진 특징 해시태그(초록, 예: #선귀). 지금 고른 태그와 맞는 것은 강조해서 왜 결과에 나왔는지 보여 줍니다.
 * 태그로 검색했는데 고른 범주의 태그가 이 아이에게 없으면, 맞는 아이 뒤에 나온 이유로 '털 정보 없음'처럼 범주별로 보여 줍니다(12-08).
 */
export function PhotoTagChips({ tags, tagMatch }: { tags: PhotoTag[]; tagMatch: TagMatch | null }) {
  const { tags: selected, listParams, species } = useSearch()
  const catalogs = useTagCatalogs()
  // 목록에 실제로 반영된 태그 기준. 고른 범주 중 이 아이에게 태그가 하나도 없는 범주
  const applied = listParams.tags ?? []
  const missing = tagMatch && tagMatch !== 'all' && applied.length && catalogs
    ? catalogs[species].categories
      .filter(c => c.tags.some(o => applied.includes(o.code)))
      .filter(c => !tags.some(t => c.tags.some(o => o.code === t.code)))
      .map(c => `${c.label} 정보 없음`)
    : []
  if (!tags.length && !missing.length) return tagMatch ? <span className="photo-tags"><span className="none">사진 태그 없음</span></span> : null
  return <span className="photo-tags">
    {tags.map(t => {
      const matched = selected.includes(t.code)
      return <span key={t.code} className={matched ? 'matched' : ''}>{hashtag(t.label)}{matched && <span className="sr-only"> (고른 태그)</span>}</span>
    })}
    {missing.map(m => <span key={m} className="none">{m}</span>)}
  </span>
}
