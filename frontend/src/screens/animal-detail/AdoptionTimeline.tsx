import { Icon } from '@/components/icons/Icon'
import { daysUntilNoticeEnd, isAvailable, parseYmd } from '@/lib/animal'
import type { Animal } from '@/types/animal'

const WEEKDAYS = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일']

/**
 * 언제 만날 수 있나요?(12-10 새 디자인, F-1안): 사진 아래, 사진 폭에 맞춘 작은 카드.
 * 왼쪽 달력 칸(입양 가능해지는 날) · 가운데 날짜 문장과 안내 · 오른쪽 D-day.
 * '공고 중'은 이용자 말로 '원래 가족을 찾는 중'이라고 쓴다(배지는 '가족 찾는 중'). 보호가 끝난 공고는 끝났다는 안내만.
 */
export function AdoptionTimeline({ animal: a }: { animal: Animal }) {
  // 보호가 끝난 공고: 상태 배지를 뺐으므로 이 자리에서 끝났다는 것과 사유를 알려 준다
  if (!a.protectedNow) return <div className="adoption-timeline detail-timeline ended">
    <div className="timeline-text"><h3>언제 만날 수 있나요?</h3><strong>보호가 끝난 공고예요</strong><p>{a.state || '공고 종료'} · 다른 친구는 아래 '다른 친구들'에서 만나 보세요</p></div>
  </div>
  const available = isAvailable(a)
  const left = daysUntilNoticeEnd(a)
  const end = parseYmd(a.noticeEnd)
  const openDay = end ? new Date(end.getTime() + 86400000) : null
  return <div className={`adoption-timeline detail-timeline ${available ? 'finished' : ''}`}>
    {openDay && <div className="timeline-calendar" aria-hidden="true"><small>{openDay.getMonth() + 1}월</small><b>{openDay.getDate()}</b><em>{WEEKDAYS[openDay.getDay()]}</em></div>}
    <div className="timeline-text">
      <h3>언제 만날 수 있나요?{!available && left !== null && <span className="timeline-dday-inline">D-{left + 1}</span>}</h3>
      {available
        ? <><strong>지금 입양 상담 가능</strong><p>원래 가족을 찾는 기간이 끝났어요<br />방문 전 보호소에 입양 가능 여부를 확인해 주세요</p></>
        : <><strong>{openDay ? `${openDay.getMonth() + 1}월 ${openDay.getDate()}일부터 입양 가능` : '공고가 끝난 뒤 입양 가능'}</strong><p>지금은 <b>원래 가족을 찾는 중</b>이에요<br />이 기간에도 전화 상담은 할 수 있어요</p></>}
    </div>
    <div className={`timeline-dday ${available ? 'done' : ''}`}>
      {available
        ? <><Icon name="check" size={22} /><small>지금 가능</small></>
        : <><small>입양까지</small><b>{left === null ? '-' : `D-${left + 1}`}</b></>}
    </div>
  </div>
}
