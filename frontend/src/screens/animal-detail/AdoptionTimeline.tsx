import { Icon } from '@/components/icons/Icon'
import { availabilityLabel, daysUntilNoticeEnd, isAvailable, nextDayLabel, shortDate } from '@/lib/animal'
import type { Animal } from '@/types/animal'

function todayLabel() {
  const d = new Date()
  return `${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`
}

/**
 * 입양까지 세 단계(12-08, H6 C안): 구조 → 공고 중 → 입양 가능. 날짜 비율로 막대를 그리지 않고 지금 단계만 강조한다.
 * (예전 막대는 점 세 개를 같은 간격에 두고 '오늘'만 날짜 비율로 그려, 구조일과 공고 시작이 같은 날이면 오늘이 공고 시작보다 앞에 보였다.)
 * 보호 중인 공고만.
 */
export function AdoptionTimeline({ animal: a }: { animal: Animal }) {
  if (!a.protectedNow) return null
  const available = isAvailable(a)
  const left = daysUntilNoticeEnd(a)
  const steps: { key: string; state: 'done' | 'current' | 'next'; title: string; date: string; note?: string }[] = [
    { key: 'rescue', state: 'done', title: '구조', date: shortDate(a.happenDate ?? a.noticeStart) },
    available
      ? { key: 'notice', state: 'done', title: '공고', date: a.noticeStart === a.noticeEnd ? shortDate(a.noticeEnd) : `${shortDate(a.noticeStart)} ~ ${shortDate(a.noticeEnd)}` }
      : { key: 'notice', state: 'current', title: '공고 중', date: `오늘 ${todayLabel()}`, note: left === 0 ? '오늘이 마지막 날' : left !== null ? `${left}일 남음` : undefined },
    available
      ? { key: 'adopt', state: 'current', title: '입양 가능', date: '지금 상담 가능' }
      : { key: 'adopt', state: 'next', title: '입양 가능', date: `${nextDayLabel(a.noticeEnd)}부터` },
  ]
  return <div className={`adoption-timeline detail-timeline ${available ? 'finished' : ''}`}>
    <div className="timeline-heading"><h3>언제 만날 수 있나요?<span className="timeline-arrow">→</span><strong>{availabilityLabel(a)}</strong></h3></div>
    <ol className="timeline-steps">
      {steps.map(s => <li key={s.key} className={s.state} aria-current={s.state === 'current' ? 'step' : undefined}>
        <i aria-hidden="true">{s.state === 'done' && <Icon name="check" size={12} />}</i>
        <b>{s.title}</b><span>{s.date}</span>{s.note && <small>{s.note}</small>}
      </li>)}
    </ol>
  </div>
}
