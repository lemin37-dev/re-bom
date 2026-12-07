import type { MapMarker } from '@/components/map/KoreaMap'

export type MarkerGroup = {
  marker: MapMarker
  members: MapMarker[]
}

export function clusterMarkers(
  markers: MapMarker[],
  zoom: number,
  enabled: boolean,
): MarkerGroup[] {
  if (!enabled) {
    return markers.map(marker => ({ marker, members: [marker] }))
  }

  const clusterDistance =
    zoom < 10 ? 76 :
    zoom < 13 ? 60 :
    zoom < 16 ? 44 : 36

  const scale = 256 * 2 ** zoom
  const project = (m: MapMarker) => {
    const sin = Math.sin(m.lat * Math.PI / 180)
    return {
      x: (m.lng + 180) / 360 * scale,
      y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * scale,
    }
  }

  const groups: MapMarker[][] = []
  const sorted = [...markers].sort((a, b) => a.id.localeCompare(b.id))

  for (const marker of sorted) {
    const p = project(marker)
    const group = groups.find(g => {
      const q = project(g[0])
      return Math.hypot(p.x - q.x, p.y - q.y) <= clusterDistance
    })

    if (group) group.push(marker)
    else groups.push([marker])
  }

  return groups.map(members => {
    if (members.length === 1) {
      return { marker: members[0], members }
    }

    const count = members.reduce(
      (sum, m) => sum + (Number(m.label) || 0), 0
    )

    return {
      members,
      marker: {
        id: `cluster:${members[0].id}`,
        lat: members.reduce((n, m) => n + m.lat, 0) / members.length,
        lng: members.reduce((n, m) => n + m.lng, 0) / members.length,
        radius: Math.min(20, 14 + Math.log2(members.length) * 1.5),
        tone: 'forest',
        label: String(count),
        tooltip: `${members.length} locations / ${count} animals`,
      },
    }
  })
}