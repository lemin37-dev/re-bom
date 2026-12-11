'use client'

import { useEffect, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type RefObject } from 'react'

/** 패널 자리·크기 (화면 기준 px). null 이면 CSS 기본 자리(오른쪽 아래) */
type Frame = { x: number; y: number; w: number; h: number }
/** 끄는 변·모서리. 글자가 든 쪽 변이 움직인다(n 위, s 아래, e 오른쪽, w 왼쪽) */
export type Edge = 'n' | 's' | 'e' | 'w' | 'nw' | 'ne' | 'sw' | 'se'

const MIN_W = 320
const MIN_H = 380
const MARGIN = 8 // 화면 가장자리와 띄울 최소 거리

function viewport() {
  return { vw: window.innerWidth, vh: window.innerHeight }
}

/** 화면 안에 들어오게 맞춘다. 창이 최소 크기보다 작으면 창 크기에 맞춘다 */
function fit(f: Frame): Frame {
  const { vw, vh } = viewport()
  const w = Math.min(Math.max(f.w, MIN_W), vw - 2 * MARGIN)
  const h = Math.min(Math.max(f.h, MIN_H), vh - 2 * MARGIN)
  return {
    w, h,
    x: Math.min(Math.max(f.x, MARGIN), vw - w - MARGIN),
    y: Math.min(Math.max(f.y, MARGIN), vh - h - MARGIN),
  }
}

/** 변·모서리를 끌 때: 끄는 쪽 변만 움직이고 반대쪽 변은 그대로 둔다 */
function resized(s: Frame, corner: Edge, dx: number, dy: number): Frame {
  const { vw, vh } = viewport()
  const size = (v: number, min: number, max: number) => Math.max(Math.min(v, max), Math.min(min, max))
  let { x, y, w, h } = s
  if (corner.includes('e')) w = size(s.w + dx, MIN_W, vw - s.x - MARGIN)
  if (corner.includes('w')) { w = size(s.w - dx, MIN_W, s.x + s.w - MARGIN); x = s.x + s.w - w }
  if (corner.includes('s')) h = size(s.h + dy, MIN_H, vh - s.y - MARGIN)
  if (corner.includes('n')) { h = size(s.h - dy, MIN_H, s.y + s.h - MARGIN); y = s.y + s.h - h }
  return { x, y, w, h }
}

/**
 * 웹 팝업 챗봇 창을 옮기고(머리 끌기) 크기를 바꾸고(네 변·네 모서리 끌기) 넓게 펴는(expanded) 상태.
 * floating 이 false(앱 시트)면 옮기기·크기 바꾸기는 하지 않고 넓게 펴기만 쓴다.
 * 자리·크기는 패널을 닫았다 열어도 남는다(ChatDock 이 틀에 있어 사라지지 않음). 창 크기가 바뀌면 화면 안으로 다시 맞춘다.
 * ref 는 부르는 쪽이 만든다(돌려주는 값에 ref 가 섞이면 그리는 중에 ref 를 읽는 것으로 보여 react-hooks/refs 에 걸린다).
 * ref 는 처음 끌 때 지금 자리를 재는 데만 쓴다(이벤트 안).
 */
export function useFloatingPanel(floating: boolean, ref: RefObject<HTMLElement | null>) {
  const [frame, setFrame] = useState<Frame | null>(null)
  const [expanded, setExpanded] = useState(false)
  const [moving, setMoving] = useState(false)

  useEffect(() => {
    if (!frame) return
    const onResize = () => setFrame(f => (f ? fit(f) : f))
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [frame])

  function now(): Frame | null {
    if (frame) return frame
    const r = ref.current?.getBoundingClientRect()
    return r ? { x: r.left, y: r.top, w: r.width, h: r.height } : null
  }

  /** 누른 채 움직이는 동안 next 로 자리를 바꾼다. 글자 선택은 막는다 */
  function track(e: ReactPointerEvent, next: (start: Frame, dx: number, dy: number) => Frame) {
    const start = now()
    if (!start || e.button !== 0) return
    e.preventDefault()
    const sx = e.clientX
    const sy = e.clientY
    setMoving(true)
    const move = (ev: PointerEvent) => setFrame(next(start, ev.clientX - sx, ev.clientY - sy))
    const up = () => {
      setMoving(false)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
  }

  /** 머리를 끌어 옮긴다. 머리 안의 버튼(닫기·넓게 보기)을 누른 것은 끌기가 아니다 */
  function startMove(e: ReactPointerEvent) {
    if (!floating || expanded || (e.target as HTMLElement).closest('button')) return
    track(e, (s, dx, dy) => fit({ ...s, x: s.x + dx, y: s.y + dy }))
  }

  function startResize(corner: Edge) {
    return (e: ReactPointerEvent) => {
      if (!floating || expanded) return
      e.stopPropagation()
      track(e, (s, dx, dy) => resized(s, corner, dx, dy))
    }
  }

  const style: CSSProperties | undefined = floating && !expanded && frame
    ? { left: frame.x, top: frame.y, width: frame.w, height: frame.h, right: 'auto', bottom: 'auto' }
    : undefined

  return {
    style, expanded, moving,
    canMove: floating && !expanded,
    toggleExpanded: () => setExpanded(v => !v),
    collapse: () => setExpanded(false),
    startMove, startResize,
  }
}
