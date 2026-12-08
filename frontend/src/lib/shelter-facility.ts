import type { ShelterSummary } from '@/types/animal'
import { apiShelterPoint, distanceKm } from './shelter-map'

export type ShelterFacility = ShelterSummary & {
  regNos: string[]
  aliases: string[]
}

const normalize = (value: string | null | undefined) =>
  (value ?? '').normalize('NFKC').toLowerCase().replace(/\s+/g, '')

const phone = (value: string | null) =>
  (value ?? '').replace(/[^0-9]/g, '')

function nameKey(value: string) {
  const key = normalize(value)
    .replace(/^(?:\(\uc0ac\)|\uc0ac\ub2e8\ubc95\uc778)/, '')

  if (key === '\ub3d9\ubd80') return '\ub3d9\ubd80\ub3d9\ubb3c\ubcf4\ud638\ud611\ud68c'

  return key
}

function facilityKey(s: ShelterSummary): string | null {
  const addr = normalize(s.addr)
  const tel = phone(s.tel)
  const name = nameKey(s.name)

  if (!addr || tel.length < 9 || !name || !apiShelterPoint(s)) return null

  return JSON.stringify([addr, tel, name, s.sido, s.sigungu])
}

export function groupShelterFacilities(
  shelters: ShelterSummary[],
): ShelterFacility[] {
  const unique = [...new Map(shelters.map(s => [s.regNo, s])).values()]
  const buckets = new Map<string, ShelterSummary[]>()

  for (const s of unique) {
    const key = facilityKey(s) ?? `single:${s.regNo}`
    const members = buckets.get(key) ?? []
    members.push(s)
    buckets.set(key, members)
  }

  const result: ShelterFacility[] = []

  function emit(members: ShelterSummary[]) {
    const ordered = [...members].sort((a, b) => a.regNo.localeCompare(b.regNo))
    const representative = ordered[0]

    const names = [...new Set(ordered.map(s => s.name))]
    const canonical = [...names].sort((a, b) =>
      Number(normalize(b) === nameKey(b)) -
      Number(normalize(a) === nameKey(a)) ||
      b.length - a.length ||
      a.localeCompare(b)
    )[0]

    result.push({
      ...representative,
      name: canonical,
      regNos: ordered.map(s => s.regNo),
      aliases: names,
      animalCount: ordered.reduce((sum, s) => sum + s.animalCount, 0),
      ...(ordered.length > 1 ? {
        facilityType: null,
        weekdayOpenTime: null,
        weekdayCloseTime: null,
        weekendOpenTime: null,
        weekendCloseTime: null,
        closedDays: null,
      } : {}),
    })
  }

  for (const members of buckets.values()) {
    const points = members.map(apiShelterPoint)
    const safe = points.every(a =>
      a !== null && points.every(b =>
        b !== null && distanceKm(a, b) <= 0.1
      )
    )

    if (members.length === 1 || safe) emit(members)
    else for (const member of members) emit([member])
  }

  return result
}
