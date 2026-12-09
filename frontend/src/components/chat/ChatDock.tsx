'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { usePathname } from 'next/navigation'
import { Icon } from '@/components/icons/Icon'
import { MascotArt } from '@/components/mascot/MascotArt'
import { isAnimalDetail } from '@/constants/routes'
import { ApiError } from '@/lib/api'
import { chatSession, postChat, postChatEvent, rememberChatTurn, type ChatSession } from '@/lib/chat-api'
import { useExperience } from '@/providers/ExperienceProvider'
import { useSearch } from '@/providers/SearchProvider'
import type { Animal } from '@/types/animal'
import type { ChatMessage, ChatReply, ChatSuggestion } from '@/types/chat'
import type { SearchSpecies } from '@/types/filters'
import { ChatReplyView } from './ChatReplyView'
import { useFloatingPanel, type Edge } from './useFloatingPanel'

const MAX_MESSAGE = 300
/** 품종 답 뒤의 '친구들 만나기'(search.breed.)·'비슷한 친구들 보기'(search.breedlike.) 카드 ID 접두어 (serving/chat/suggest.py) */
const BREED_FRIENDS = 'search.breed'

/** 축종별 챗봇: 강아지는 리멍이(멍이), 고양이는 봄냥이(냥이). 검색창의 강아지·고양이 탭과 같은 축종이다 */
const BOTS: Record<SearchSpecies, { mascot: 'remeong' | 'bomnyang'; title: string; tab: string; hello: string; example: string; focusHint: string }> = {
  dog: { mascot: 'remeong', title: '멍이에게 물어보기', tab: '강아지 · 멍이',
    hello: '어떤 강아지를 찾고 있는지 말로 알려 주세요. 조건이 바뀌면 왼쪽 목록도 같이 바뀌어요.',
    example: '예: 서울에 사는 얌전한 소형견 보여 줘 · 말티즈는 어떤 성격이야?',
    focusHint: '지금 열린 아이의 건강·성격·보호센터와 품종 정보도 물어볼 수 있어요.' },
  cat: { mascot: 'bomnyang', title: '냥이에게 물어보기', tab: '고양이 · 냥이',
    hello: '어떤 고양이를 찾고 있는지 말로 알려 주세요. 조건이 바뀌면 왼쪽 목록도 같이 바뀌어요.',
    example: '예: 경기도에 있는 순한 아기 고양이 보여 줘',
    focusHint: '지금 열린 아이의 건강·성격·보호센터를 물어볼 수 있어요.' },
}
const SPECIES_NAME: Record<SearchSpecies, string> = { dog: '강아지', cat: '고양이' }
/** 크기 바꾸는 손잡이: 네 변(얇은 띠)과 네 모서리 */
const EDGES: Edge[] = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se']
const EMPTY: Record<SearchSpecies, ChatMessage[]> = { dog: [], cat: [] }

/** 지금 왼쪽에 열린 공고 번호. 목록이면 null */
function focusOf(pathname: string) {
  return isAnimalDetail(pathname) ? decodeURIComponent(pathname.slice('/animals/'.length)) : null
}

/**
 * 챗봇 버튼과 패널. 웹은 오른쪽 아래에 뜨는 팝업 창(화면 높이의 60%쯤), 앱(sheet)은 아래에서 올라오는 시트.
 * 틀(ExperienceShell)에 있어 검색 ↔ 상세를 오가도 대화가 이어집니다.
 */
export function ChatDock({ sheet }: { sheet: boolean }) {
  const pathname = usePathname()
  // 카드를 누른 뒤 경로가 바뀌기 전에 물어도 그 아이를 focus 로 보내도록 경로가 따라올 때까지 기억한다
  const openedFocus = useRef<string | null>(null)
  useEffect(() => { openedFocus.current = null }, [pathname])
  const focus = focusOf(pathname)
  const { species, chooseSpecies, applyChat, chatContext } = useSearch()
  const { openAnimal, backToResults, navigate } = useExperience()
  const [open, setOpen] = useState(false)
  // 대화는 축종(검색 탭)마다 따로 이어 간다. 탭을 바꾸면 그 축종의 대화가 보인다
  const [sessions, setSessions] = useState<Record<SearchSpecies, ChatSession | null>>({ dog: null, cat: null })
  const [byTab, setByTab] = useState<Record<SearchSpecies, ChatMessage[]>>(EMPTY)
  const session = sessions[species]
  const messages = byTab[species]
  const bot = BOTS[species]
  const other: SearchSpecies = species === 'dog' ? 'cat' : 'dog'
  const [draft, setDraft] = useState('')
  const [waiting, setWaiting] = useState(false)
  // 웹 팝업은 머리를 끌어 옮기고 네 변·모서리로 크기를 바꾼다. 넓게 보기는 웹·앱 모두(앱 시트는 화면 전체 높이)
  const panelRef = useRef<HTMLElement>(null)
  const panel = useFloatingPanel(!sheet, panelRef)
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

  function push(tab: SearchSpecies, message: ChatMessage) {
    setByTab(prev => ({ ...prev, [tab]: [...prev[tab], message] }))
  }

  function ensureSession(tab: SearchSpecies) {
    setSessions(prev => prev[tab] ? prev : { ...prev, [tab]: chatSession(focus ? 'detail' : 'panel', tab) })
  }

  function openPanel() {
    ensureSession(species)
    setOpen(true)
  }

  /** 멍이·냥이 탭: 검색창의 축종도 같이 바꾼다(왼쪽 목록과 챗봇이 같은 축종을 보게) */
  function switchTab(next: SearchSpecies) {
    if (next === species || sending.current) return
    ensureSession(next)
    chooseSpecies(next)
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
    const tab = species
    push(tab, { kind: 'user', text: message })
    setDraft('')
    setWaiting(true)
    postChat({ sessionId: session.id, message, entry: session.entry, tab, focusDesertionNo: openedFocus.current ?? focus, suggestionId, ...chatContext() })
      .then((reply: ChatReply) => {
        push(tab, { kind: 'bot', reply })
        rememberChatTurn(session, tab, reply.turn)
        if (reply.intent === 'search' && reply.fallback !== 'turn_limit') {
          applyChat(reply.conditions, reply.restText)
          // 품종 카드('친구들 만나기'·'비슷한 친구들 보기'): 조건을 채운 목록을 보여 주려고 상세에서 목록으로 돌아간다
          if (suggestionId?.startsWith(BREED_FRIENDS) && focusOf(pathname)) backToResults()
        }
      })
      .catch(e => push(tab, { kind: 'error', text: e instanceof ApiError && e.status === 0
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
    if (s.href) { // 입양 안내 페이지의 그 단계로 간다. 앱은 시트가 화면을 덮으므로 내린다
      if (sheet) setOpen(false)
      navigate(s.href)
      return
    }
    send(s.message, s.id)
  }

  return <>
    {!open && <button ref={buttonRef} type="button" className={`chat-fab ${sheet ? 'sheet' : ''}`} onClick={openPanel} aria-haspopup="dialog" aria-label="챗봇에게 물어보기">
      <Icon name="chat" size={22} /><span>물어보기</span>
    </button>}
    {open && sheet && <div className="chat-backdrop" onClick={closePanel} aria-hidden="true" />}
    {open && <section ref={panelRef} style={panel.style} aria-labelledby="chat-panel-title"
      className={`chat-panel ${sheet ? 'sheet' : 'popup'} ${panel.expanded ? 'expanded' : ''} ${panel.moving ? 'moving' : ''}`}
      role="dialog" aria-modal={sheet || panel.expanded}
      onKeyDown={e => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        if (panel.expanded) panel.collapse() // 넓게 보기면 Esc 는 먼저 원래 크기로
        else closePanel()
      }}>
      {panel.canMove && EDGES.map(c => <span key={c} className={`chat-resize ${c}`} onPointerDown={panel.startResize(c)} aria-hidden="true" />)}
      <header className={`chat-header ${panel.canMove ? 'movable' : ''}`} onPointerDown={panel.startMove}
        onDoubleClick={e => { if (!(e.target as HTMLElement).closest('button')) panel.toggleExpanded() }}>
        <span className={`chat-avatar ${bot.mascot}`}><MascotArt mascot={bot.mascot} pose="portrait" /></span>
        <div className="chat-title"><span className="eyebrow">대화로 찾기</span><h2 id="chat-panel-title">{bot.title}</h2></div>
        {/* 축종 바꾸기: 지금이 아닌 쪽 얼굴을 보인다. 대화는 축종마다 따로 남고, 검색창 탭도 같이 바뀐다(switchTab) */}
        <button type="button" className="chat-switch" onClick={() => switchTab(other)} disabled={waiting}
          aria-label={`${SPECIES_NAME[other]} 대화로 바꾸기`} title={`${SPECIES_NAME[other]} 대화로 바꾸기`}>
          <MascotArt mascot={BOTS[other].mascot} pose="portrait" className="chat-tab-face" />{SPECIES_NAME[other]}<Icon name="swap" size={14} />
        </button>
        <button type="button" className="icon-button" onClick={panel.toggleExpanded} aria-pressed={panel.expanded}
          aria-label={panel.expanded ? '원래 크기로' : '넓게 보기'} title={panel.expanded ? '원래 크기로 (Esc)' : '넓게 보기'}>
          <Icon name={panel.expanded ? 'shrink' : 'expand'} />
        </button>
        <button type="button" className="icon-button" onClick={closePanel} aria-label="챗봇 닫기"><Icon name="close" /></button>
      </header>
      <div className="chat-log" ref={logRef} role="log" aria-live="polite" aria-busy={waiting}>
        {messages.length === 0 && <div className="chat-bot chat-hello">
          <p>{bot.hello}</p>
          <p className="chat-hint">{focus ? bot.focusHint : bot.example}</p>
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
