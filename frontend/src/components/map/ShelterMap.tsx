'use client'

import { useEffect, useRef, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { kakaoEnabled, placeOf } from '@/lib/kakao'
import type { AnimalShelter } from '@/types/animal'

/**
 * 상세의 보호소 위치 지도 (카카오맵). 보호소 이름으로 장소를 찾고, 없으면 주소로 찾아 핀을 꽂습니다.
 * 카카오 키가 없거나 위치를 못 찾으면 자리표시와 카카오맵 검색 링크를 보여 줍니다.
 */
export function ShelterMap({ shelter }: { shelter: AnimalShelter }) {
  const box = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'none'>('loading')
  const query = [shelter.name, shelter.addr].filter(Boolean).join(' ')

  useEffect(() => {
    let alive = true
    placeOf(shelter.name, shelter.addr).then(hit => {
      if (!alive) return
      if (!hit || !box.current) return setState('none')
      const m = hit.k.maps
      const pos = new m.LatLng(hit.lat, hit.lng)
      const map = new m.Map(box.current, { center: pos, level: 4, scrollwheel: false })
      new m.Marker({ position: pos, map })
      map.addControl(new m.ZoomControl(), m.ControlPosition.RIGHT)
      setState('ready')
    })
    return () => { alive = false }
  }, [shelter.name, shelter.addr])

  return <div className="shelter-map">
    <div ref={box} className="shelter-map-canvas" />
    {state !== 'ready' && <div className="shelter-map-placeholder"><Icon name="pin" size={30} /><strong>{shelter.name}</strong><span>{state === 'loading' ? '지도를 불러오는 중이에요' : kakaoEnabled() ? '지도에서 위치를 찾지 못했어요' : '지도를 불러오지 못했어요'}</span></div>}
    <a className="text-link shelter-map-link" href={`https://map.kakao.com/link/search/${encodeURIComponent(query)}`} target="_blank" rel="noreferrer">카카오맵에서 크게 보기<Icon name="arrow" size={14} /></a>
  </div>
}
