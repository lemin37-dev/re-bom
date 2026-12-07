import { AnimalPhoto } from '@/components/animal/AnimalPhoto'
import { Icon } from '@/components/icons/Icon'
import { cardMeta, isAvailable, statusLabel } from '@/lib/animal'
import type { Animal } from '@/types/animal'
import type { ChatAiNote, ChatLabel, ChatReply, ChatSuggestion } from '@/types/chat'

const LABEL_CLASS: Record<ChatLabel, string> = {
  '공고': 'notice', 'AI 판단(사진)': 'ai', 'AI 판단(공고 글)': 'ai', 'AI 판단(사진·공고 글)': 'ai', '품종 자료': 'breed',
  '검색 유사도': 'similar',
}

/** 챗봇 답 한 턴. 위에서부터 챗봇 답(근거 배지)·품종 자료 출처 → 찾은 아이 카드(1..N) → AI 판단 → 선택 카드.
 * AI 판단은 태깅 AI 가 공고 사진·글을 보고 미리 정리한 값이라, 챗봇이 한 말과 섞이지 않게 따로 보인다 */
export function ChatReplyView({ reply, latest, disabled, onOpen, onSuggest }: {
  reply: ChatReply
  /** 마지막 답에만 선택 카드를 보인다 */
  latest: boolean
  disabled: boolean
  onOpen: (animal: Animal) => void
  onSuggest: (suggestion: ChatSuggestion) => void
}) {
  return <div className="chat-bot">
    <div className="chat-answer">
      {reply.sentences.map((s, i) => <p className="chat-sentence" key={i}>
        {s.evidence.length > 0 && <span className={`chat-label ${LABEL_CLASS[s.label]}`}>{s.label}</span>}{s.text}
      </p>)}
      {(reply.references?.length ?? 0) > 0 && <p className="chat-references">
        <span>출처</span>
        {reply.references.map((r, i) => <span key={i}>{r.url
          ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.label}</a>
          : r.label}</span>)}
      </p>}
    </div>
    {reply.animals.length > 0 && <section className="chat-results" aria-label="찾은 아이들">
      <h3 className="chat-section-title">찾은 아이</h3>
      <ol className="chat-animals">
        {reply.animals.map((a, i) => <li key={a.id}><ChatAnimalCard animal={a} no={i + 1} onOpen={onOpen} /></li>)}
      </ol>
    </section>}
    {reply.aiNotes.length > 0 && <ChatAiNotes notes={reply.aiNotes} />}
    {latest && reply.suggestions.length > 0 && <div className="chat-suggestions">
      {reply.suggestions.map(s => <button key={s.id} type="button" disabled={disabled} onClick={() => onSuggest(s)}>{s.label}</button>)}
    </div>}
  </div>
}

function ChatAiNotes({ notes }: { notes: ChatAiNote[] }) {
  return <section className="chat-ai" aria-label="AI 판단">
    <h3 className="chat-section-title">AI 판단 <span>공고 사진·글을 보고 AI 가 미리 정리한 값이에요. 챗봇 답과 별개예요.</span></h3>
    <ul>
      {notes.map(n => <li key={`${n.animal ?? 0}-${n.basis}`}>
        {n.animal !== null && <span className="chat-animal-no" aria-label={`${n.animal}번`}>{n.animal}</span>}
        <span className="chat-label ai">{n.basis}</span>
        <span className="chat-ai-items">{n.items.join(' · ')}</span>
      </li>)}
    </ul>
  </section>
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
