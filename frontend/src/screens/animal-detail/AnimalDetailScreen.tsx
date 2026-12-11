'use client'

import { useEffect, useState } from 'react'
import { MascotState } from '@/components/mascot/MascotState'
import { ROUTES } from '@/constants/routes'
import { animalTitle } from '@/lib/animal'
import { ApiError, fetchAnimal, fetchAnimals } from '@/lib/api'
import { useExperience } from '@/providers/ExperienceProvider'
import { useViewMode } from '@/providers/ViewModeProvider'
import type { Animal } from '@/types/animal'
import { AnimalDetail } from './AnimalDetail'

const SIMILAR_COUNT = 4
/** 무작위 위치에서 한 번에 받는 묶음 크기. 이 안에서 4장을 무작위로 고름 */
const SIMILAR_CHUNK = 12

/** 목록에서 n개를 무작위로 (Fisher–Yates) */
function pickRandom<T>(list: T[], n: number): T[] {
  const a = [...list]
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]]
  }
  return a.slice(0, n)
}

type Loaded = { id: string; animal: Animal | null; similar: Animal[]; error: string | null; notFound: boolean }

/** /animals/[id] 화면: 공고를 불러와 현재 모드와 화면 이동 동작을 AnimalDetail에 연결합니다. */
export function AnimalDetailScreen({ id }: { id: string }) {
  const { mode } = useViewMode()
  const { actionTarget, backToResults, navigate, openAnimal } = useExperience()
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    fetchAnimal(id, signal)
      .then(async animal => {
        document.title = `${animalTitle(animal)} | RE:봄`
        // 상세는 바로 보여 주고, 다른 친구들은 뒤에서 따로 불러와 채움(12-10). 같은 시·도 목록 요청이 1~2초씩 걸려 상세 전체가 늦게 뜨던 문제
        setLoaded({ id, animal, similar: [], error: null, notFound: false })
        // 다른 친구들: 같은 시·도 보호소의 같은 종·보호 중 공고에서 무작위 4개(자기 자신 제외), 웹은 4장 1줄(12-10).
        // 마릿수를 먼저 알고 무작위 위치(offset) 한 곳에서 12마리를 받아, 자기 자신을 빼고 그 안에서 무작위 4개(요청 2번). 그 시·도에 4마리가 안 되면 전국에서. 실패하면 이 칸만 숨김.
        // 사진 벡터로 닮은 아이를 찾는 API(/animals/{id}/similar)가 생기기 전까지 이 방식 유지 (front_notice_filter_spec R1, 11-23 결정)
        const nationwide = { species: animal.species, state: 'protect' as const, size: 1 }
        const sido = animal.shelter?.sido
        const similar = await (sido ? fetchAnimals({ ...nationwide, region: [sido] }, signal) : Promise.resolve(null))
          .then(local => local && local.total > SIMILAR_COUNT ? { base: { ...nationwide, region: [sido!] }, total: local.total } : fetchAnimals(nationwide, signal).then(all => ({ base: nationwide, total: all.total })))
          .then(({ base, total }) => fetchAnimals({ ...base, size: SIMILAR_CHUNK, offset: Math.floor(Math.random() * Math.max(1, total - SIMILAR_CHUNK + 1)) }, signal))
          .then(page => pickRandom(page.items.filter(p => p.id !== animal.id), SIMILAR_COUNT))
          .catch(() => [])
        if (!signal.aborted && similar.length) setLoaded(prev => prev && prev.id === id ? { ...prev, similar } : prev)
      })
      .catch(e => {
        if (signal.aborted) return
        const notFound = e instanceof ApiError && e.status === 404
        setLoaded({ id, animal: null, similar: [], error: e instanceof ApiError ? e.message : '공고를 불러오지 못했어요.', notFound })
      })
    return () => controller.abort()
  }, [id, retry])

  if (!loaded || loaded.id !== id) return <section className="expanded-detail"><MascotState kind="loading" /></section>
  if (!loaded.animal) {
    return <section className="expanded-detail">
      <MascotState kind={loaded.notFound ? 'not-found' : 'error'} detail={loaded.notFound ? null : loaded.error} serverHint={!loaded.notFound && !!loaded.error?.includes('연결')}>
        {loaded.notFound
          ? <button className="primary-button" onClick={backToResults}>입양 찾기로 돌아가기</button>
          : <button className="primary-button" onClick={() => setRetry(n => n + 1)}>다시 불러오기</button>}
      </MascotState>
    </section>
  }
  // 다른 아이로 이동하면 갤러리·모달 상태를 새로 시작하도록 key를 둡니다.
  return <AnimalDetail key={loaded.animal.id} animal={loaded.animal} similar={loaded.similar} compact={mode === 'app'} actionTarget={actionTarget} onBack={backToResults} onGuide={() => navigate(ROUTES.guide)} onOpen={openAnimal} />
}
