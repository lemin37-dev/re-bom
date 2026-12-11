'use client'

import { useSearch } from '@/providers/SearchProvider'

/**
 * 검색 결과 위 안내(12-08). 순서 설명은 이용자가 이미 기대하는 동작이라 두지 않고,
 * 예상과 다른 동작 하나만 알립니다: 태그를 고르면 같은 범주에서 다른 태그가 붙은 아이(예: 복슬복슬을 고르면 짧은 털)는
 * API 가 결과에서 뺍니다(serving/tags.py exclusive). 태그 정보가 없는 아이는 뒤에 남습니다.
 */
export function ResultNote({ className = 'result-note' }: { className?: string }) {
  const { searched, searching, matched } = useSearch()
  if (!searched || searching || matched === null) return null
  return <p className={className}>고른 태그와 다른 아이는 빼고 보여 드려요.</p>
}
