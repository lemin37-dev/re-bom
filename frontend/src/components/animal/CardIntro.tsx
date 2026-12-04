/** 카드의 한 줄 소개 (두 줄까지). 카드 글에서 고른 털색·성격, 없으면 공고 원문 */
export function CardIntro({ intro }: { intro: { text: string; source: 'card' | 'quote' } | null }) {
  if (!intro) return null
  return intro.source === 'card'
    ? <blockquote className="card-intro">{intro.text}</blockquote>
    : <blockquote className="card-intro">“{intro.text}”</blockquote>
}
