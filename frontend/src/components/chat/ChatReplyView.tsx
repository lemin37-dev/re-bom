import { AnimalPhoto } from '@/components/animal/AnimalPhoto'
import { Icon } from '@/components/icons/Icon'
import { cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import type { Animal } from '@/types/animal'
import type { ChatAiNote, ChatLabel, ChatReply, ChatSuggestion } from '@/types/chat'

/** 친구 만나기 카드('○○ 친구들 만나기'·'○○와 비슷한 친구들 보기'·'경기 강아지 만나기'). 서버 suggest.breed_friends·breed_like·region_friends 의 ID 머리 */
const FRIEND_PREFIXES = ['search.breed.', 'search.breedlike.', 'search.region.']

const LABEL_CLASS: Record<ChatLabel, string> = {
  '공고': 'notice', 'AI 판단(사진)': 'ai', 'AI 판단(공고 글)': 'ai', 'AI 판단(사진·공고 글)': 'ai', '품종 자료': 'breed',
  '검색 유사도': 'similar', '입양 안내': 'adopt', '보호 현황': 'stats',
}

/** 챗봇 답 한 턴. 위에서부터 챗봇 답(근거 배지)·품종 자료 출처 → 찾은 아이 카드(1..N) → AI 판단 → 선택 카드.
 * AI 판단은 태깅 AI 가 공고 사진·글을 보고 미리 정리한 값이라, 챗봇이 한 말과 섞이지 않게 따로 보인다.
 * 이번 답의 카드에 대한 값은 그 카드 바로 아래에 붙이고, 나머지(공고 하나에 대한 답, 앞 턴 카드 번호)만 따로 모은다 */
export function ChatReplyView({ reply, latest, disabled, onOpen, onSuggest }: {
  reply: ChatReply
  /** 마지막 답에만 선택 카드를 보인다 */
  latest: boolean
  disabled: boolean
  onOpen: (animal: Animal) => void
  onSuggest: (suggestion: ChatSuggestion) => void
}) {
  const cards = reply.animals.length
  const onCard = (n: ChatAiNote) => n.animal !== null && n.animal <= cards
  const rest = reply.aiNotes.filter(n => !onCard(n))
  // 둘째 줄: 품종 친구 카드와 다른 화면으로 가는 카드(입양 절차 0N단계 보기)
  const isFriend = (s: ChatSuggestion) => !!s.href || FRIEND_PREFIXES.some(p => s.id.startsWith(p))
  const asks = reply.suggestions.filter(s => !isFriend(s))
  const friends = reply.suggestions.filter(isFriend)
  return <div className="chat-bot">
    <div className="chat-answer">
      {reply.sentences.map((s, i) => <p className="chat-sentence" key={i}>
        {s.evidence.length > 0 && <span className={`chat-label ${LABEL_CLASS[s.label]}`}>{s.topic ?? s.label}</span>}{s.text}
      </p>)}
      {/* 출처는 한 문장으로: '출처: Wikidata, Re:봄 보호 공고' (12-09: 줄마다 나뉘어 보였다). 설명(note)은 그 출처 뒤 괄호 */}
      {(reply.references?.length ?? 0) > 0 && <p className="chat-references">
        <strong>출처: </strong>
        {reply.references.map((r, i) => <span key={i}>{i > 0 && ', '}{r.url
          ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.label}</a>
          : r.label}{r.note && <span className="chat-reference-note"> ({r.note})</span>}</span>)}
      </p>}
    </div>
    {reply.animals.length > 0 && <section className="chat-results" aria-label="찾은 아이들">
      <h3 className="chat-section-title">찾은 아이</h3>
      <ol className="chat-animals">
        {reply.animals.map((a, i) => <li key={a.id}>
          <ChatAnimalCard animal={a} no={i + 1} onOpen={onOpen} />
          <ChatCardNotes notes={reply.aiNotes.filter(n => n.animal === i + 1)} />
        </li>)}
      </ol>
    </section>}
    {rest.length > 0 && <ChatAiNotes notes={rest} />}
    {/* 품종 답: 이어 물을 질문(1~2개) 줄과 '○○ 친구들 만나기'·'비슷한 친구들' 줄을 나눈다(12-09) */}
    {latest && [asks, friends].filter(group => group.length > 0).map((group, row) =>
      <div key={row} className="chat-suggestions">
        {group.map(s => <button key={s.id} type="button" disabled={disabled} onClick={() => onSuggest(s)}>{s.label}</button>)}
      </div>)}
  </div>
}

function ChatAiNotes({ notes }: { notes: ChatAiNote[] }) {
  return <section className="chat-ai" aria-label="AI 판단">
    <h3 className="chat-section-title">AI 판단 <span>공고 사진·글을 보고 AI 가 미리 정리한 값이에요.</span></h3>
    <ul>
      {notes.map(n => <li key={`${n.animal ?? 0}-${n.basis}`}>
        {n.animal !== null && <span className="chat-animal-no" aria-label={`${n.animal}번`}>{n.animal}</span>}
        <span className="chat-label ai">{n.basis}</span>
        <span className="chat-ai-items">{n.items.join(' · ')}</span>
      </li>)}
    </ul>
  </section>
}

/** 카드 바로 아래 AI 판단 한 줄: 사진·공고 글 판단 값을 칩으로. 없으면 그리지 않는다 */
function ChatCardNotes({ notes }: { notes: ChatAiNote[] }) {
  if (notes.length === 0) return null
  return <p className="chat-card-ai" aria-label="AI 판단">
    <span className="chat-card-ai-title">AI 판단</span>
    {notes.map(n => <span className="chat-card-ai-group" key={n.basis}>
      <span className="chat-card-ai-basis">{n.basis}</span>
      {n.items.map(item => <span className="chat-card-ai-chip" key={item}>{item}</span>)}
    </span>)}
  </p>
}

/** 패널용 작은 카드. 기존 카드(PetCard)의 정보만 쓴다 */
function ChatAnimalCard({ animal: a, no, onOpen }: { animal: Animal; no: number; onOpen: (a: Animal) => void }) {
  return <button type="button" className="chat-animal" onClick={() => onOpen(a)} aria-label={`${no}번 ${a.kind}, ${cardMeta(a)}, ${a.center}. 왼쪽에 열기`}>
    <span className="chat-animal-no" aria-hidden="true">{no}</span>
    <span className="chat-animal-visual"><AnimalPhoto animal={a} small /></span>
    <span className="chat-animal-copy">
      <strong>{a.kind}</strong>
      <span>{cardMeta(a)}</span>
      <span className="chat-animal-center"><Icon name="pin" size={12} />{a.center}</span>
    </span>
    <span className={`status-badge inline ${isAvailable(a) ? '' : 'pending'}`}>{statusLabel(a)}</span>
  </button>
}
