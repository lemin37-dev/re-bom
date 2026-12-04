'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { usePathname } from 'next/navigation'
import { Icon } from '@/components/icons/Icon'
import { isAnimalDetail } from '@/constants/routes'
import { ApiError } from '@/lib/api'
import { chatSession, postChat, postChatEvent, rememberChatTurn, type ChatSession } from '@/lib/chat-api'
import { useExperience } from '@/providers/ExperienceProvider'
import { useSearch } from '@/providers/SearchProvider'
import type { Animal } from '@/types/animal'
import type { ChatMessage, ChatReply, ChatSuggestion } from '@/types/chat'
import { ChatReplyView } from './ChatReplyView'

const MAX_MESSAGE = 300

/** 지금 왼쪽에 열린 공고 번호. 목록이면 null */
function focusOf(pathname: string) {
  return isAnimalDetail(pathname) ? decodeURIComponent(pathname.slice('/animals/'.length)) : null
}

/**
 * 챗봇 버튼과 패널. 웹은 오른쪽 패널, 앱(sheet)은 아래에서 올라오는 시트.
 * 틀(ExperienceShell)에 있어 검색 ↔ 상세를 오가도 대화가 이어집니다.
 */
export function ChatDock({ sheet }: { sheet: boolean }) {
  const pathname = usePathname()
  // 카드를 누른 뒤 경로가 바뀌기 전에 물어도 그 아이를 focus 로 보내도록 경로가 따라올 때까지 기억한다
  const openedFocus = useRef<string | null>(null)
  useEffect(() => { openedFocus.current = null }, [pathname])
  const focus = focusOf(pathname)
  const { species, applyChat, chatContext } = useSearch()
  const { openAnimal } = useExperience()
  const [open, setOpen] = useState(false)
  const [session, setSession] = useState<ChatSession | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState('')
  const [waiting, setWaiting] = useState(false)
  // state 는 다시 그린 뒤에야 바뀌어 같은 틱의 두 번째 입력(Enter 연타)을 못 막는다. 응답이 올 때까지 ref 로 막는다
  const sending = useRef(false)
  const logRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)

  const lastReply = messages.findLast((m): m is Extract<ChatMessage, { kind: 'bot' }> => m.kind === 'bot')?.reply ?? null
  const ended = lastReply?.fallback === 'turn_limit'

  useEffect(() => {
    if (open) inputRef.current?.focus()
    else if (returnFocus.current) { returnFocus.current = false; buttonRef.current?.focus() }
  }, [open])
  useEffect(() => {
    const log = logRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [messages, waiting])

  function push(message: ChatMessage) {
    setMessages(prev => [...prev, message])
  }

  function openPanel() {
    setSession(prev => prev ?? chatSession(focus ? 'detail' : 'panel'))
    setOpen(true)
  }

  function closePanel() {
    if (session && lastReply) postChatEvent(session.id, lastReply.turn, 'panel_close', null)
    returnFocus.current = true
    setOpen(false)
  }

  function send(text: string, suggestionId: string | null = null) {
    const message = text.trim().slice(0, MAX_MESSAGE)
    if (!session || !message || sending.current || ended) return
    sending.current = true
    push({ kind: 'user', text: message })
    setDraft('')
    setWaiting(true)
    postChat({ sessionId: session.id, message, entry: session.entry, tab: species, focusDesertionNo: openedFocus.current ?? focus, suggestionId, ...chatContext() })
      .then((reply: ChatReply) => {
        push({ kind: 'bot', reply })
        rememberChatTurn(reply.turn)
        if (reply.intent === 'search' && reply.fallback !== 'turn_limit') applyChat(reply.conditions, reply.restText)
      })
      .catch(e => push({ kind: 'error', text: e instanceof ApiError && e.status === 0
        ? '챗봇 서버에 연결하지 못했어요. 잠시 뒤에 다시 물어봐 주세요.'
        : '답을 만들지 못했어요. 다시 한 번 물어봐 주세요.' }))
      .finally(() => { sending.current = false; setWaiting(false) })
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(draft)
  }

  function openCard(turn: number, animal: Animal) {
    if (session) postChatEvent(session.id, turn, 'card_open', animal.id)
    if (focusOf(pathname) !== animal.id) openedFocus.current = animal.id
    openAnimal(animal)
    // 앱은 시트가 화면을 덮으므로 내려서 상세를 보이게 한다 (사용자가 닫은 것이 아니라 panel_close 는 보내지 않음)
    if (sheet) setOpen(false)
  }

  function suggest(turn: number, s: ChatSuggestion) {
    if (session) postChatEvent(session.id, turn, 'suggestion_click', s.id)
    send(s.message, s.id)
  }

  return <>
    {!open && <button ref={buttonRef} type="button" className={`chat-fab ${sheet ? 'sheet' : ''}`} onClick={openPanel} aria-haspopup="dialog" aria-label="챗봇에게 물어보기">
      <Icon name="chat" size={22} /><span>물어보기</span>
    </button>}
    {open && sheet && <div className="chat-backdrop" onClick={closePanel} aria-hidden="true" />}
    {open && <section className={`chat-panel ${sheet ? 'sheet' : 'side'}`} role="dialog" aria-modal={sheet} aria-labelledby="chat-panel-title"
      onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); closePanel() } }}>
      <header className="chat-header">
        <div><span className="eyebrow">대화로 찾기</span><h2 id="chat-panel-title">봄이에게 물어보기</h2></div>
        <button type="button" className="icon-button" onClick={closePanel} aria-label="챗봇 닫기"><Icon name="close" /></button>
      </header>
      <div className="chat-log" ref={logRef} role="log" aria-live="polite" aria-busy={waiting}>
        {messages.length === 0 && <div className="chat-bot chat-hello">
          <p>어떤 아이를 찾고 있는지 말로 알려 주세요. 조건이 바뀌면 왼쪽 목록도 같이 바뀌어요.</p>
          <p className="chat-hint">{focus ? '지금 열린 아이의 건강·성격·보호소도 물어볼 수 있어요.' : '예: 서울에 사는 얌전한 소형견 보여 줘'}</p>
        </div>}
        {messages.map((m, i) => m.kind === 'user'
          ? <p key={i} className="chat-user">{m.text}</p>
          : m.kind === 'error'
            ? <p key={i} className="chat-error" role="alert">{m.text}</p>
            : <ChatReplyView key={i} reply={m.reply} latest={m.reply === lastReply} disabled={waiting || ended}
                onOpen={a => openCard(m.reply.turn, a)} onSuggest={s => suggest(m.reply.turn, s)} />)}
        {waiting && <div className="chat-typing" aria-label="답을 쓰는 중"><span /><span /><span /></div>}
      </div>
      <form className="chat-form" onSubmit={onSubmit}>
        <input ref={inputRef} value={draft} onChange={e => setDraft(e.target.value)} maxLength={MAX_MESSAGE} disabled={ended}
          placeholder={ended ? '이 대화는 여기까지예요' : '궁금한 것을 물어보세요'} aria-label="챗봇에게 보낼 말" />
        <button type="submit" className="chat-send" disabled={waiting || ended || !draft.trim()} aria-label="보내기"><Icon name="arrow" size={18} /></button>
      </form>
    </section>}
  </>
}
