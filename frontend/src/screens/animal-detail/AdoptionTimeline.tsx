import { availabilityLabel, isAvailable, noticeProgress, shortDate } from '@/lib/animal'
import type { Animal } from '@/types/animal'

function todayLabel() {
  const d = new Date()
  return `${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`
}

/** 구조일 → 공고 시작 → 공고 종료 도표. '이후 입양 가능' 은 도표 위 공고 종료 점에. 보호 중인 공고만 */
export function AdoptionTimeline({ animal: a }: { animal: Animal }) {
  if (!a.protectedNow) return null
  const available = isAvailable(a)
  const progress = noticeProgress(a)
  return <div className={`adoption-timeline detail-timeline ${available ? 'finished' : ''}`}>
    <div className="timeline-heading"><h3>언제 만날 수 있나요?<span className="timeline-arrow">→</span><strong>{availabilityLabel(a)}</strong></h3></div>
    <div className="timeline-track"><div style={{ width: `${progress}%` }} /><span className="today-marker" style={{ left: `${progress}%` }}>오늘 {todayLabel()}</span>{!available && <span className="end-marker">이후 입양 가능</span>}<i /><i /><i /></div>
    <div className="timeline-labels"><span><b>{shortDate(a.happenDate)}</b>구조일</span><span><b>{shortDate(a.noticeStart)}</b>공고 시작</span><span><b>{shortDate(a.noticeEnd)}</b>공고 종료</span></div>
  </div>
}
