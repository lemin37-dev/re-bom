'use client'

import { useState, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { PetCard } from '@/components/animal/PetCard'
import { Icon } from '@/components/icons/Icon'
import { ShelterMap } from '@/components/map/ShelterMap'
import { SectionTitle } from '@/components/ui/SectionTitle'
import { introLines } from '@/lib/animal'
import { breedSizeOf } from '@/lib/breed-size'
import type { Animal } from '@/types/animal'
import { SupportCards } from '../common/SupportCards'
import { AdoptionTimeline } from './AdoptionTimeline'
import { DetailInformation } from './DetailInformation'
import { DetailModal, type DetailModalKind } from './DetailModal'
import { PetGallery } from './PetGallery'
import { ProfilePanel } from './ProfilePanel'
import { reportTelClick } from '@/lib/chat-api'

const sectionLabels = ['이 아이 이야기', '보호센터', '이 지역 입양 혜택', '같은 종류의 친구']

type Props = {
  animal: Animal
  similar: Animal[]
  onBack: () => void
  onGuide: () => void
  onOpen: (a: Animal) => void
  /** 앱 모드: 정보 섹션을 접고, 문의 버튼을 하단 고정 영역(actionTarget)에 표시 */
  compact?: boolean
  actionTarget?: HTMLElement | null
}

/**
 * 공고 상세. 위: 사진 | 필수 정보·문의 버튼. 그 아래: 입양 시점 도표 → 이 아이 이야기(사진 옆에 다 못 담은 글)
 * → 보호소(카카오 지도) → 이 지역 입양 혜택 → 같은 종류의 친구
 */
export function AnimalDetail({ animal: a, similar, onBack, onGuide, onOpen, compact = false, actionTarget }: Props) {
  const breedSize = breedSizeOf(a.kind)
  const [gallery, setGallery] = useState(0)
  const [modal, setModal] = useState<DetailModalKind | null>(null)
  // 전화는 휴대폰(앱 화면)에서만 실제로 걸리므로 그때만 챗봇 퍼널에 남긴다
  const onTel = () => { if (compact) reportTelClick(a.id) }
  const [checked, setChecked] = useState<string[]>([])
  const center = a.shelter
  const lines = introLines(a.intro)
  // 보호소가 작성한 글: 공고 특징·사회성·건강 원문. '.' 처럼 글자가 없는 값은 없는 것으로
  const originals = [a.quote, a.sociality, a.healthNote].map(t => t?.trim() ?? '').filter(t => /[\p{L}\p{N}]/u.test(t))
  const sizeSources = breedSize?.sources.filter(s => s !== '팀 결정') ?? []

  function jumpToSection(e: MouseEvent, index: number) {
    if (!compact) return
    e.preventDefault()
    const section = document.getElementById(`pet-section-${index}`)
    if (section instanceof HTMLDetailsElement) section.open = true
    section?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return <section className="expanded-detail">
    <div className="breadcrumb" aria-label="현재 경로"><button onClick={onBack}>입양 찾기</button><span>›</span><button onClick={onBack}>검색 결과</button><span>›</span><strong>상세</strong></div>
    <div className="profile-layout">
      <PetGallery animal={a} view={gallery} onView={setGallery} />
      <ProfilePanel animal={a} compact={compact} onContact={() => setModal('contact')} onChecklist={() => setModal('checklist')} />
    </div>

    <AdoptionTimeline animal={a} />
    <div className="detail-section-nav">{sectionLabels.map((label, i) => <a href={`#pet-section-${i}`} key={label} onClick={e => jumpToSection(e, i)}>{label}</a>)}</div>

    <DetailInformation compact={compact} id="pet-section-0" number="01" title="이 아이 이야기" sub="보호센터가 남긴 글을 바탕으로 정리했어요.">
      {/* 정리한 줄이 없으면 그 줄은 숨기고 보호소 글만. 둘 다 없으면 안내 한 줄(12-08) */}
      {lines.length > 0 && <ul className="story-lines">{lines.map(([k, v]) => <li key={k}><b>{k}</b><span>{v}</span></li>)}</ul>}
      {originals.length > 0
        ? <div className="story-originals"><small>보호센터가 남긴 글</small><p>{originals.join(' ')}</p></div>
        : lines.length === 0 && <p className="story-empty">보호센터가 남긴 설명이 없어요. 성격이나 건강은 보호센터에 물어봐 주세요.</p>}
      {breedSize && <p className="story-note"><Icon name="leaf" size={14} />{breedSize.lines.map(l => `${breedSize.showNames ? `${l.name} ` : ''}${l.label}`).join(' · ')}<small>품종 대표 몸무게{sizeSources.length ? ` · 출처 ${sizeSources.join(' · ')}` : ''}</small></p>}
      <p className="reference-note">새로운 환경에서는 다른 모습을 보일 수 있어요. 함께 지내는 모습은 보호센터와 충분히 이야기해 주세요.</p>
    </DetailInformation>

    <DetailInformation compact={compact} id="pet-section-1" number="02" title="보호센터">
      <div className="shelter-detail-layout">
        <div className="shelter-contact"><h3>{center.name}</h3><p><Icon name="pin" size={16} />{center.addr || '주소 미기재'}</p><p>전화 <strong>{center.tel ? <a href={`tel:${center.tel}`} onClick={onTel}>{center.tel}</a> : '미기재'}</strong></p><p>운영 시간 <strong>보호센터 확인 필요</strong></p><button className="outline-button" onClick={() => setModal('contact')}>문의 전 안내 확인하기<Icon name="arrow" size={15} /></button></div>
        <ShelterMap shelter={center} />
      </div>
    </DetailInformation>

    <section className="information-section" id="pet-section-2">
      <div className="section-with-link"><SectionTitle number="03" title="이 지역의 입양 혜택" sub={`보호센터 관할 ${center.sido ?? ''} ${center.sigungu ?? ''} 기준 · 입양비 지원은 보통 입양한 보호센터의 지역에서 신청해요`} /><button className="text-link" onClick={onGuide}>입양 절차 안내 보기<Icon name="arrow" size={16} /></button></div>
      <SupportCards region={center.sido ?? ''} district={center.sigungu ?? ''} />
    </section>

    {similar.length > 0 && <section className="similar-section" id="pet-section-3"><SectionTitle number="04" title="같은 종류의 친구" sub="같은 종류의 다른 친구도 천천히 만나 보세요." /><div className="similar-grid">{similar.map(p => <PetCard key={p.id} animal={p} onOpen={onOpen} />)}</div></section>}

    {compact && actionTarget && createPortal(<div className="mobile-detail-actions"><button className="outline-button" onClick={() => setModal('checklist')}><Icon name="check" size={18} /><span>준비물</span></button><button className="peach-button" onClick={() => setModal('contact')}>보호센터에 문의하기<Icon name="arrow" size={18} /></button></div>, actionTarget)}
    <DetailModal kind={modal} onTel={onTel} center={center} noticeNumber={a.noticeNo} checked={checked} onChecked={setChecked} onClose={() => setModal(null)} />
  </section>
}
