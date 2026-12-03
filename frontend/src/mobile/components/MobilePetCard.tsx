'use client'

import { AnimalPhoto } from '@/components/animal/AnimalPhoto'
import { CardIntro } from '@/components/animal/CardIntro'
import { FilterChips } from '@/components/animal/FilterChips'
import { PhotoTagChips } from '@/components/animal/PhotoTagChips'
import { RankDebugBox } from '@/components/animal/RankDebugBox'
import { Reasons } from '@/components/animal/Reasons'
import { Icon } from '@/components/icons/Icon'
import { cardIntro, cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import type { Animal } from '@/types/animal'

/** 앱 세로형 동물 카드. featured는 목록 첫 카드 강조 */
export function MobilePetCard({ animal: a, onOpen, featured = false }: { animal: Animal; onOpen: (a: Animal) => void; featured?: boolean }) {
  const available = isAvailable(a)
  return <button className={`mobile-pet-card ${featured ? 'featured-pet' : ''}`} onClick={() => onOpen(a)}>
    <div className="mobile-pet-visual"><AnimalPhoto animal={a} />{featured && <span className="mobile-pet-greeting">우리, 만나 볼까요?</span>}</div>
    <div className="mobile-pet-copy">
      <div className="mobile-pet-title"><div className="card-title"><h3>{a.kind}</h3><span className="mobile-pet-meta">{cardMeta(a)}</span></div><span className={`status-badge inline ${available ? '' : 'pending'}`}>{statusLabel(a)}</span>{a.score !== undefined && <span>매칭 <b>{a.score}%</b></span>}</div>
      <FilterChips animal={a} />
      <PhotoTagChips tags={a.photoTags} tagMatch={a.tagMatch} />
      <CardIntro intro={cardIntro(a)} />
      <RankDebugBox rank={a.rank} />
      {!!a.reasons?.length && <div className="mobile-pet-reasons"><span>잘 맞는 이유</span><Reasons animal={a} /></div>}
      <div className="mobile-pet-center"><Icon name="pin" size={14} /><span>{a.center}</span>{a.distance !== undefined && <b>{a.distance}km</b>}</div>
    </div>
  </button>
}
