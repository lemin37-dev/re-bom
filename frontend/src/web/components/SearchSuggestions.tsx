'use client'

import { Icon } from '@/components/icons/Icon'
import { filtersForSuggestion, searchSuggestions } from '@/data/filters'
import { useSearch } from '@/providers/SearchProvider'

export function SearchSuggestions() {
  const { filters, search, species } = useSearch()
  return <div className="suggestions"><span>이렇게 찾아보세요</span>
    {searchSuggestions[species].map(text => <button key={text} onClick={() => search(text, filtersForSuggestion(text, filters))}>{text}<Icon name="arrow" size={13} /></button>)}
  </div>
}
