import { FilterChips } from '@/components/animal/FilterChips'
import { PhotoTagChips } from '@/components/animal/PhotoTagChips'
import { Icon } from '@/components/icons/Icon'
import { cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import type { Animal } from '@/types/animal'

const UNCONFIRMED = '보호센터 확인 필요'

/** 사진 옆에 모아 둘 필수 정보 [이름, 값]. 값이 없으면 '보호소 확인 필요' 로 보여 줌 */
function keyFacts(a: Animal): [string, string][] {
  return [
    ['성별', a.gender],
    ['출생 연도', a.birthYear ? `${a.birthYear}년생` : UNCONFIRMED],
    ['체중 · 크기', a.kg !== null ? (a.size ? `${a.weightLabel} · ${a.size}` : a.weightLabel) : UNCONFIRMED],
    ['털색', a.color],
    ['중성화', a.neutered === 'Y' ? '함' : a.neutered === 'N' ? '안 함' : UNCONFIRMED],
    ['예방접종', a.vaccinationCheck || UNCONFIRMED],
    ['건강검진', a.healthCheck || UNCONFIRMED],
    ['발견 장소', a.happenPlace || UNCONFIRMED],
    ['보호센터', a.center],
    ['공고 번호', a.noticeNo || UNCONFIRMED],
  ]
}

/** 앱 화면에서 나눠 보여 줄 묶음 [제목, 항목 이름] */
const FACT_GROUPS: [string, string[]][] = [
  ['이 아이', ['성별', '출생 연도', '체중 · 크기', '털색', '중성화']],
  ['보호 · 건강', ['예방접종', '건강검진', '발견 장소', '보호센터', '공고 번호']],
]

function FactList({ facts }: { facts: [string, string][] }) {
  return <dl className="key-facts">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd className={v === UNCONFIRMED ? 'unconfirmed' : ''}>{v}</dd></div>)}</dl>
}

/** 상세 상단 오른쪽: 상태 · 품종 · 해시태그 · 필수 정보 · (매칭 이유) · (웹) 문의 버튼 */
export function ProfilePanel({ animal: a, compact, onContact, onChecklist }: { animal: Animal; compact: boolean; onContact: () => void; onChecklist: () => void }) {
  const available = isAvailable(a)
  return <div className="profile-panel">
    <div className="profile-heading">
      <div className="card-title"><h1>{a.kind}</h1><span className="profile-meta">{cardMeta(a)}</span></div>
      <span className={`inline-status ${available ? '' : 'pending'}`}>{statusLabel(a)}</span>
    </div>
    <div className="card-hashtags profile-hashtags"><FilterChips animal={a} /><PhotoTagChips tags={a.photoTags} tagMatch={null} /></div>
    {/* 웹은 두 쌍씩 한 표, 앱은 한 줄에 한 쌍씩 '이 아이'·'보호·건강' 두 묶음(12-08) */}
    {compact
      ? FACT_GROUPS.map(([title, keys]) => <div className="key-facts-group" key={title}><h2>{title}</h2><FactList facts={keyFacts(a).filter(([k]) => keys.includes(k))} /></div>)
      : <FactList facts={keyFacts(a)} />}
    {a.score !== undefined && <div className="why-box">
      <h2><Icon name="leaf" size={18} />왜 이 아이일까요?<span>매칭 {a.score}%</span></h2>
      {a.reasons?.map(([label, source]) => <div className="why-line" key={label}><span className={`why-dot ${source === '사진' ? 'peach' : source === '조건' ? 'sage' : 'green'}`} /><span>{label}</span><small>{source}</small></div>)}
    </div>}
    {!compact && <div className="profile-actions"><button className="peach-button" onClick={onContact}>보호센터에 문의하기<Icon name="arrow" size={18} /></button><button className="outline-button" onClick={onChecklist}><Icon name="check" size={16} />방문 전 체크리스트</button></div>}
    <p className="reference-note">입양 가능 여부는 방문 전 보호센터에 꼭 확인해 주세요.</p>
  </div>
}
