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

/** 0 ~ total-1 사이 서로 다른 무작위 위치 n개. 상세를 열 때마다 다른 친구가 보이게 */
function randomOffsets(total: number, n: number): number[] {
  const picked = new Set<number>()
  while (picked.size < Math.min(n, total)) picked.add(Math.floor(Math.random() * total))
  return [...picked]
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
        // 다른 친구들: 같은 시·도 보호소의 같은 종·보호 중 공고에서 무작위 4개(자기 자신 제외), 웹은 4장 1줄(12-10).
        // 마릿수를 먼저 알고 무작위 위치(offset) 5곳에서 1마리씩 받아 자기 자신을 빼고 4개. 그 시·도에 4마리가 안 되면 전국에서. 실패하면 이 칸만 숨김.
        // 사진 벡터로 닮은 아이를 찾는 API(/animals/{id}/similar)가 생기기 전까지 이 방식 유지 (front_notice_filter_spec R1, 11-23 결정)
        const nationwide = { species: animal.species, state: 'protect' as const, size: 1 }
        const sido = animal.shelter?.sido
        const similar = await (sido ? fetchAnimals({ ...nationwide, region: [sido] }, signal) : Promise.resolve(null))
          .then(local => local && local.total > SIMILAR_COUNT ? { base: { ...nationwide, region: [sido!] }, total: local.total } : fetchAnimals(nationwide, signal).then(all => ({ base: nationwide, total: all.total })))
          .then(({ base, total }) => Promise.all(randomOffsets(total, SIMILAR_COUNT + 1).map(offset => fetchAnimals({ ...base, offset }, signal))))
          .then(pages => pages.flatMap(p => p.items).filter((p, i, all) => p.id !== animal.id && all.findIndex(q => q.id === p.id) === i).slice(0, SIMILAR_COUNT))
          .catch(() => [])
        if (!signal.aborted) setLoaded({ id, animal, similar, error: null, notFound: false })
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
