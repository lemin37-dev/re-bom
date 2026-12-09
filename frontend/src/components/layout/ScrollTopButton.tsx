'use client'

import { useEffect, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { useExperience } from '@/providers/ExperienceProvider'
import { useViewMode } from '@/providers/ViewModeProvider'

/** 이만큼 내려가면 버튼을 보입니다(검색창이 화면에서 거의 사라지는 정도) */
const SHOW_AFTER = 600

/**
 * 맨 위로 버튼(12-08, G4 A안). 오른쪽 아래, 챗봇 '물어보기' 버튼이 있으면 그 바로 위에 둡니다.
 * 챗봇이 없는 화면(보호센터·입양 안내·서비스 소개)에서는 그 자리에 놓입니다.
 * 웹은 창(window), 앱 모드는 모바일 프레임의 스크롤 영역을 봅니다(useScrollMemory 와 같은 기준).
 */
export function ScrollTopButton({ aboveChat }: { aboveChat: boolean }) {
  const { scrollRef } = useExperience()
  const { mode } = useViewMode()
  const [shown, setShown] = useState(false)

  useEffect(() => {
    const target: Window | HTMLElement | null = mode === 'app' ? scrollRef.current : window
    if (!target) return
    const read = () => setShown((mode === 'app' ? scrollRef.current?.scrollTop ?? 0 : window.scrollY) > SHOW_AFTER)
    read()
    target.addEventListener('scroll', read, { passive: true })
    return () => target.removeEventListener('scroll', read)
  }, [mode, scrollRef])

  const toTop = () => {
    if (mode === 'app') scrollRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
    else window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  return <button type="button" aria-label="맨 위로" title="맨 위로" onClick={toTop}
    className={`scroll-top ${mode === 'app' ? 'sheet' : ''} ${aboveChat ? 'above-chat' : ''} ${shown ? 'shown' : ''}`}>
    <Icon name="arrow" size={18} />
  </button>
}
