'use client'

import { useId, useState } from 'react'
import { Icon } from '@/components/icons/Icon'
import { useTagCatalogs } from '@/hooks/useTagCatalog'
import { useSearch } from '@/providers/SearchProvider'
import type { TagOption } from '@/types/tags'

/**
 * 사진 태그로 찾기: 큰 범주를 눌러 상세 태그 고르기 → 고른 태그.
 * 검색 탭(강아지·고양이)의 태그 세트를 보여 줍니다(고양이 태그 세트는 준비 중). 태그를 누르면 바로 다시 검색합니다.
 * 웹은 검색 카드 아래, 앱은 검색 박스 안에 놓이며 compact 로 크기만 맞춥니다.
 */
export function TagPicker({ compact = false }: { compact?: boolean }) {
  const catalogs = useTagCatalogs()
  const { tags, toggleTag, clearTags, species, photoCovers } = useSearch()
  const [open, setOpen] = useState<string | null>(null)
  const panelId = useId()

  if (!catalogs) return null
  // 사진으로 찾을 때는 털·귀·눈매를 사진이 대신 봅니다 (12-01 결정). 고른 태그는 보내지 않습니다
  if (photoCovers) return <section className={`tag-picker ${compact ? 'compact' : ''}`} aria-label="사진 태그로 찾기">
    <div className="tag-picker-head">
      <strong>태그로 찾기</strong>
      <span>사진으로 찾는 동안은 털·귀·눈매를 사진이 대신 봐요. 사진을 빼면 다시 고를 수 있어요.</span>
    </div>
  </section>
  const catalog = catalogs[species]
  const categories = catalog?.categories ?? []

  const byCode = new Map<string, TagOption>(categories.flatMap(c => c.tags.map(t => [t.code, t] as const)))
  const openCategory = categories.find(c => c.key === open)
  const chip = (t: TagOption) => {
    const on = tags.includes(t.code)
    return <button key={t.code} type="button" className={`tag-chip ${on ? 'on' : ''}`} aria-pressed={on}
      disabled={!on && t.count === 0} onClick={() => toggleTag(t.code)}>
      {on && <Icon name="check" size={12} />}{t.label}
    </button>
  }

  return <section className={`tag-picker ${compact ? 'compact' : ''}`} aria-label="사진 태그로 찾기">
    <div className="tag-picker-head">
      <strong>태그로 찾기</strong>
      <span>대표 사진을 보고 AI가 붙인 태그예요</span>
    </div>

    {!categories.length && <p className="tag-empty">고양이 태그는 준비 중이에요. 고양이 특성에 맞는 태그를 따로 만들고 있어요.</p>}

    {categories.length > 0 && <div className="tag-row">
      <span className="tag-row-label">범주</span>
      <div className="tag-chips">
        {categories.map(c => {
          const picked = c.tags.filter(t => tags.includes(t.code)).length
          const isOpen = open === c.key
          return <button key={c.key} type="button" className={`tag-category ${isOpen ? 'open' : ''} ${picked ? 'picked' : ''}`}
            aria-expanded={isOpen} aria-controls={isOpen ? panelId : undefined} onClick={() => setOpen(isOpen ? null : c.key)}>
            {c.label}{picked > 0 && <b>{picked}</b>}<Icon name="plus" size={12} />
          </button>
        })}
      </div>
    </div>}

    {openCategory && <div className="tag-panel" id={panelId} role="group" aria-label={`${openCategory.label} 상세 태그`}>
      <div className="tag-chips">{openCategory.tags.map(chip)}</div>
      <p>고른 것과 다른 태그가 붙은 아이는 빼고, 맞는 아이부터 보여 드려요. 태그가 아직 없는 아이는 뒤에 남겨요. 같은 범주에서 여러 개를 고르면 그중 하나만 맞아도 돼요.</p>
    </div>}

    {tags.length > 0 && <div className="tag-row tag-selected">
      <span className="tag-row-label">고른 태그</span>
      <div className="tag-chips">
        {tags.map(code => <button key={code} type="button" className="tag-chip on removable"
          onClick={() => toggleTag(code)} aria-label={`${byCode.get(code)?.label ?? code} 태그 빼기`}>
          {byCode.get(code)?.label ?? code}<Icon name="close" size={12} />
        </button>)}
        <button type="button" className="tag-clear" onClick={clearTags}>모두 지우기</button>
      </div>
    </div>}
  </section>
}
