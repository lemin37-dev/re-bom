'use client'

import { useEffect, useRef, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { kakaoEnabled, loadKakao } from '@/lib/kakao'
import { apiShelterPoint } from '@/lib/shelter-map'
import type { AnimalShelter } from '@/types/animal'

export function ShelterMap({ shelter }: { shelter: AnimalShelter }) {
  const box = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'none'>('loading')
  const query = [shelter.name, shelter.addr].filter(Boolean).join(' ')

  useEffect(() => {
    let alive = true
    let cleanup: (() => void) | undefined

    setState('loading')

    const point = apiShelterPoint(shelter)

    if (!point) {
      setState('none')
      return
    }

    loadKakao().then(k => {
      if (!alive) return
      if (!k || !box.current) {
        setState('none')
        return
      }

      const el = box.current
      const m = k.maps
      const pos = new m.LatLng(point.lat, point.lng)
      const map = new m.Map(el, {
        center: pos,
        level: 4,
        scrollwheel: false,
      })

      const marker = new m.Marker({ position: pos, map })
      map.addControl(new m.ZoomControl(), m.ControlPosition.RIGHT)

      const observer = new ResizeObserver(() => {
        if (el.clientWidth > 0 && el.clientHeight > 0) {
          map.relayout()
          map.setCenter(pos)
        }
      })

      observer.observe(el)

      cleanup = () => {
        observer.disconnect()
        marker.setMap(null)
        el.replaceChildren()
      }

      setState('ready')
    }).catch(() => {
      if (alive) setState('none')
    })

    return () => {
      alive = false
      cleanup?.()
    }
  }, [shelter.lat, shelter.lng, shelter.coordinateStatus])

  return <div className="shelter-map">
    <div ref={box} className="shelter-map-canvas" />
    {state !== 'ready' && <div className="shelter-map-placeholder"><Icon name="pin" size={30} /><strong>{shelter.name}</strong><span>{state === 'loading' ? '지도를 불러오는 중이에요' : kakaoEnabled() ? '지도에서 위치를 찾지 못했어요' : '지도를 불러오지 못했어요'}</span></div>}
    <a className="text-link shelter-map-link" href={`https://map.kakao.com/link/search/${encodeURIComponent(query)}`} target="_blank" rel="noreferrer">카카오맵에서 크게 보기<Icon name="arrow" size={14} /></a>
  </div>
}
