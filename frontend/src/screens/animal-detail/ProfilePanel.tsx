import { useState } from 'react'
import { PhotoTagChips } from '@/components/animal/PhotoTagChips'
import { Icon } from '@/components/icons/Icon'
import { introLines } from '@/lib/animal'
import { breedSizeOf } from '@/lib/breed-size'
import type { Animal } from '@/types/animal'

const UNCONFIRMED = '보호소 확인 필요'

/** 사진 옆 요약 카드의 정보 [이름, 값]. 값이 없으면 '보호소 확인 필요' 로 보여 줌. 앞 6개는 큰 칸, 나머지는 아래 줄 */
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
    ['보호소', a.center],
    ['공고 번호', a.noticeNo || UNCONFIRMED],
  ]
}
const TILE_COUNT = 6

/** '순함, 겁많음' → 칩 낱말. 괄호 안 쉼표는 나누지 않음 ('회복함(피부병, 귀염증)') */
function chipWords(v: string): string[] {
  return v.split(/,\s*(?![^()]*\))/).map(w => w.trim()).filter(Boolean)
}

/**
 * 상세 상단 오른쪽 요약 카드(12-10 새 디자인, C안): 이름 · 사진 태그 · 핵심 6칸 · 보호소가 남긴 글(말풍선) · 나머지 정보 줄.
 * 주황 조건 해시태그와 상태 배지는 빼고(일정 카드가 대신 알려 줌), 예전 '이 아이 이야기' 섹션의 글을 이 카드로 옮겼다.
 * 말풍선 아래는 탭 두 개(12-10): '공고 정보'(건강검진·발견 장소·보호소·공고 번호 2열, 기본) · '이 아이 특징'(공고 글에서 정리한 줄을 칩으로).
 * 정리한 줄이 없어도 탭은 늘 보이고, 특징 탭에 안내 문구를 둔다.
 */
export function ProfilePanel({ animal: a, compact, onContact, onChecklist }: { animal: Animal; compact: boolean; onContact: () => void; onChecklist: () => void }) {
  const facts = keyFacts(a)
  // 보호소가 작성한 글: 공고 특징·사회성·건강 원문. '.' 처럼 글자가 없는 값은 없는 것으로
  const originals = [a.quote, a.sociality, a.healthNote].map(t => t?.trim() ?? '').filter(t => /[\p{L}\p{N}]/u.test(t))
  // 공고 글에서 정리한 줄(성격 등). 위 칸과 겹치는 털색·크기는 introLines 가 이미 뺌
  const lines = introLines(a.intro)
  const breedSize = breedSizeOf(a.kind)
  const sizeSources = breedSize?.sources.filter(s => s !== '팀 결정') ?? []
  const value = (v: string) => v === UNCONFIRMED ? 'unconfirmed' : ''
  const [current, setTab] = useState<'notice' | 'traits'>('notice')

  return <div className="profile-panel">
    <div className="profile-card">
      <div className="profile-heading"><div className="card-title"><h1>{a.kind}</h1></div></div>
      {!!a.photoTags?.length && <div className="card-hashtags profile-hashtags"><PhotoTagChips tags={a.photoTags} tagMatch={null} /></div>}
      <dl className="key-tiles">{facts.slice(0, TILE_COUNT).map(([k, v]) => <div key={k}><dt>{k}</dt><dd className={value(v)}>{v}</dd></div>)}</dl>
      <div className="shelter-note">
        <div className="shelter-note-who"><span aria-hidden="true"><Icon name="pin" size={14} /></span>{a.center}에서 남긴 글</div>
        {originals.length > 0
          ? <p className="shelter-note-bubble">{originals.join(' ')}</p>
          : <p className="shelter-note-bubble empty">보호소가 남긴 설명이 없어요. 성격이나 건강은 보호소에 물어봐 주세요.</p>}
      </div>
      <div className="profile-tabs" role="tablist" aria-label="아이 정보">
        {([['notice', '공고 정보'], ['traits', '이 아이 특징']] as const).map(([id, label]) =>
          <button key={id} type="button" role="tab" id={`profile-tab-${id}`} aria-controls={`profile-tabpanel-${id}`} aria-selected={current === id}
            className={current === id ? 'active' : ''} onClick={() => setTab(id)}>{label}</button>)}
      </div>
      {/* 두 탭을 같은 칸에 겹쳐 두고 안 고른 쪽은 숨김 → 카드 높이가 높은 탭에 맞춰져 탭을 바꿔도 출렁이지 않음 */}
      <div className="profile-tabpanels">
        <div className="profile-tabpanel" role="tabpanel" id="profile-tabpanel-notice" aria-labelledby="profile-tab-notice" aria-hidden={current !== 'notice'} data-active={current === 'notice'}>
          <dl className="notice-grid">{facts.slice(TILE_COUNT).map(([k, v]) => <div key={k}><dt>{k}</dt><dd className={value(v)}>{v}</dd></div>)}</dl>
        </div>
        <div className="profile-tabpanel" role="tabpanel" id="profile-tabpanel-traits" aria-labelledby="profile-tab-traits" aria-hidden={current !== 'traits'} data-active={current === 'traits'}>
          {lines.length > 0 ? <dl className="trait-chips">
            {lines.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{chipWords(v).map(w => <span key={w}>{w}</span>)}</dd></div>)}
          </dl> : <div className="traits-empty"><span aria-hidden="true"><Icon name="leaf" size={20} /></span><strong>아직 정리된 특징이 없어요</strong><p>성격이나 건강은 보호소에 물어봐 주세요.</p></div>}
          {breedSize && <p className="story-note"><Icon name="leaf" size={14} />{breedSize.lines.map(l => `${breedSize.showNames ? `${l.name} ` : ''}${l.label}`).join(' · ')}<small>품종 대표 몸무게{sizeSources.length ? ` · 출처 ${sizeSources.join(' · ')}` : ''}</small></p>}
        </div>
      </div>
    </div>
    {a.score !== undefined && <div className="why-box">
      <h2><Icon name="leaf" size={18} />왜 이 아이일까요?<span>매칭 {a.score}%</span></h2>
      {a.reasons?.map(([label, source]) => <div className="why-line" key={label}><span className={`why-dot ${source === '사진' ? 'peach' : source === '조건' ? 'sage' : 'green'}`} /><span>{label}</span><small>{source}</small></div>)}
    </div>}
    {!compact && <div className="profile-actions"><button className="peach-button" onClick={onContact}>보호소에 문의하기<Icon name="arrow" size={18} /></button><button className="outline-button" onClick={onChecklist}><Icon name="check" size={16} />방문 전 체크리스트</button></div>}
    {/* 방문 전 확인 안내(12-10, 파랑 한 문장): 공고는 입소 당시 기준이라 지금과 다를 수 있음 */}
    <p className="adopt-check-note"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="12" cy="12" r="10" /><path d="M12 11v6M12 7.5v.01" /></svg>공고 내용은 보호소에 들어온 날 기준이라 지금과 다를 수 있어요.{' '}<br />방문 전 보호소에 꼭 확인해 주세요.</p>
  </div>
}
