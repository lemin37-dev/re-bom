import { Icon } from '@/components/icons/Icon'
import { cardIntro, cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import type { Animal } from '@/types/animal'
import { AnimalPhoto } from './AnimalPhoto'
import { CardIntro } from './CardIntro'
import { FilterChips } from './FilterChips'
import { PhotoTagChips } from './PhotoTagChips'
import { RankDebugBox } from './RankDebugBox'
import { Reasons } from './Reasons'

/** 그리드형 동물 카드 (웹 검색 결과, 상세의 비슷한 아이들) */
export function PetCard({ animal: a, onOpen }: { animal: Animal; onOpen: (a: Animal) => void }) {
  const available = isAvailable(a)
  return <button className="animal-card" onClick={() => onOpen(a)}>
    <div className="animal-visual"><AnimalPhoto animal={a} />{a.score !== undefined && <span className="match-badge">매칭 <strong>{a.score}%</strong></span>}</div>
    <div className="card-body"><div className="card-title-row"><div className="card-title"><h3>{a.kind}</h3><span className="animal-meta">{cardMeta(a)}</span></div><span className={`status-badge inline ${available ? '' : 'pending'}`}>{statusLabel(a)}</span></div><FilterChips animal={a} /><PhotoTagChips tags={a.photoTags} tagMatch={a.tagMatch} /><CardIntro intro={cardIntro(a)} /><RankDebugBox rank={a.rank} />{!!a.reasons?.length && <><span className="reason-label">매칭 이유</span><Reasons animal={a} /></>}
      <div className="card-bottom"><p><Icon name="pin" size={14} />{a.center}{a.distance !== undefined && <b>· {a.distance}km</b>}</p></div>
    </div>
  </button>
}
