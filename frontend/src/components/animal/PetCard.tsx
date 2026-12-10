import { Icon } from '@/components/icons/Icon'
import { STATUS_HINT } from '@/components/search/StatusLegend'
import { ROUTES } from '@/constants/routes'
import { cardIntro, cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import { isPlainClick } from '@/lib/navigation'
import type { Animal } from '@/types/animal'
import { AnimalPhoto } from './AnimalPhoto'
import { CardIntro } from './CardIntro'
import { FilterChips } from './FilterChips'
import { PhotoTagChips } from './PhotoTagChips'
import { Reasons } from './Reasons'

/** 그리드형 동물 카드 (웹 검색 결과, 상세의 다른 친구들). 상세 주소로 가는 링크라 새 탭으로도 열 수 있습니다(12-08).
 * 검색 결과 그리드에서는 카드 안 칸(사진·이름·태그·특징·매칭 이유·보호소)이 subgrid 로 같은 줄 카드끼리 높이를 맞춥니다(12-10, components.css) */
export function PetCard({ animal: a, onOpen, lessSimilar = false }: { animal: Animal; onOpen: (a: Animal) => void; lessSimilar?: boolean }) {
  const available = isAvailable(a)
  return <a className="animal-card" href={ROUTES.animal(a.id)} onClick={e => { if (isPlainClick(e)) { e.preventDefault(); onOpen(a) } }}>
    <div className="animal-visual"><AnimalPhoto animal={a} />{lessSimilar && <span className="less-similar-badge">조금 덜 비슷해요</span>}{a.score !== undefined && <span className="match-badge">매칭 <strong>{a.score}%</strong></span>}</div>
    <div className="card-body"><div className="card-title-row"><div className="card-title"><h3>{a.kind}</h3><span className="animal-meta">{cardMeta(a)}</span></div><span className={`status-badge inline ${available ? '' : 'pending'}`} title={available ? STATUS_HINT.available : STATUS_HINT.pending}>{statusLabel(a)}</span></div><div className="card-hashtags"><FilterChips animal={a} /><PhotoTagChips tags={a.photoTags} tagMatch={a.tagMatch} /></div><CardIntro intro={cardIntro(a)} reserve /><div className="card-reasons">{!!a.reasons?.length && <><span className="reason-label">매칭 이유</span><Reasons animal={a} /></>}</div>
      <div className="card-bottom"><p><Icon name="pin" size={14} />{a.center}{a.distance !== undefined && <b>· {a.distance}km</b>}</p></div>
    </div>
  </a>
}
