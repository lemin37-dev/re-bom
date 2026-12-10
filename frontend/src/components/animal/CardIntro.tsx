/** 카드의 한 줄 소개 (두 줄까지). 카드 글에서 고른 털색·성격, 없으면 공고 원문 */
export function CardIntro({ intro, reserve = false }: { intro: { text: string; source: 'card' | 'quote' } | null; reserve?: boolean }) {
  // reserve: 웹 그리드 카드는 소개가 없어도 두 줄 자리를 비워 두어 아래 보호센터 줄 높이를 맞춤(12-09)
  if (!intro) return reserve ? <blockquote className="card-intro card-intro-space" aria-hidden="true" /> : null
  return intro.source === 'card'
    ? <blockquote className="card-intro"><span className="card-intro-text">{intro.text}</span></blockquote>
    : <blockquote className="card-intro"><span className="card-intro-text">“{intro.text}”</span></blockquote>
}
