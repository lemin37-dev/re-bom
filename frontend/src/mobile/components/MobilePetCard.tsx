'use client'

import { AnimalPhoto } from '@/components/animal/AnimalPhoto'
import { CardIntro } from '@/components/animal/CardIntro'
import { FilterChips } from '@/components/animal/FilterChips'
import { PhotoTagChips } from '@/components/animal/PhotoTagChips'
import { Reasons } from '@/components/animal/Reasons'
import { Icon } from '@/components/icons/Icon'
import { STATUS_HINT } from '@/components/search/StatusLegend'
import { ROUTES } from '@/constants/routes'
import { cardIntro, cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import { isPlainClick } from '@/lib/navigation'
import type { Animal } from '@/types/animal'

/** 앱 세로형 동물 카드. featured는 목록 첫 카드 강조. 상세 주소로 가는 링크(길게 눌러 새 탭 등, 12-08) */
export function MobilePetCard({ animal: a, onOpen, featured = false }: { animal: Animal; onOpen: (a: Animal) => void; featured?: boolean }) {
  const available = isAvailable(a)
  return <a className={`mobile-pet-card ${featured ? 'featured-pet' : ''}`} href={ROUTES.animal(a.id)} onClick={e => { if (isPlainClick(e)) { e.preventDefault(); onOpen(a) } }}>
    <div className="mobile-pet-visual"><AnimalPhoto animal={a} />{featured && <span className="mobile-pet-greeting">우리, 만나 볼까요?</span>}</div>
    <div className="mobile-pet-copy">
      <div className="mobile-pet-title"><div className="card-title"><h3>{a.kind}</h3><span className="mobile-pet-meta">{cardMeta(a)}</span></div><span className={`status-badge inline ${available ? '' : 'pending'}`} title={available ? STATUS_HINT.available : STATUS_HINT.pending}>{statusLabel(a)}</span>{a.score !== undefined && <span>매칭 <b>{a.score}%</b></span>}</div>
      <div className="card-hashtags"><FilterChips animal={a} /><PhotoTagChips tags={a.photoTags} tagMatch={a.tagMatch} /></div>
      <CardIntro intro={cardIntro(a)} />
      {!!a.reasons?.length && <div className="mobile-pet-reasons"><span>잘 맞는 이유</span><Reasons animal={a} /></div>}
      <div className="mobile-pet-center"><Icon name="pin" size={14} /><span>{a.center}</span>{a.distance !== undefined && <b>{a.distance}km</b>}</div>
    </div>
  </a>
}
