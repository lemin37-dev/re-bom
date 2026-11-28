import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import { SearchLab } from '@/screens/search-lab/SearchLab'

export const metadata: Metadata = { title: '검색 실험실 | RE:봄', robots: { index: false } }

/** 로컬 검색 품질 실험실. 개발 서버(pnpm dev)에서만 열리고 배포 빌드에서는 404 */
export default function LabPage() {
  if (process.env.NODE_ENV !== 'development') notFound()
  return <SearchLab />
}
