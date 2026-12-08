import type { MouseEvent } from 'react'

/**
 * 링크를 그냥 누른 것인지(같은 탭에서 열기). Ctrl·Cmd·Shift·Alt·휠 클릭처럼 새 탭·새 창으로 여는 클릭은 false 라
 * 브라우저 기본 동작에 맡깁니다(12-08 카드 링크).
 */
export function isPlainClick(e: MouseEvent) {
  return !e.defaultPrevented && e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey
}
