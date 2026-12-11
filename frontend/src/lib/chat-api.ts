import { API_BASE_URL, ApiError, toAnimal, type ApiAnimal } from '@/lib/api'
import type { ChatEntry, ChatEventName, ChatReply, ChatRequest } from '@/types/chat'
import type { SearchSpecies } from '@/types/filters'

type ApiChatReply = Omit<ChatReply, 'animals'> & { animals: ApiAnimal[] }

async function postJson(path: string, body: unknown, signal?: AbortSignal) {
  let res: Response
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST', signal, body: JSON.stringify(body),
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, '챗봇 서버에 연결할 수 없어요.')
  }
  if (!res.ok) throw new ApiError(res.status, `챗봇 서버 오류 (${res.status})`)
  return res
}

/** 한 턴 묻고 답 받기 (POST /chat). 스트리밍 없이 한 번에 온다 */
export async function postChat(req: ChatRequest, signal?: AbortSignal): Promise<ChatReply> {
  const reply = (await (await postJson('/chat', req, signal)).json()) as ApiChatReply
  // references 는 품종 정보(chat-answer-v3)와 함께 생긴 칸이라, 그 전 API 면 빈 목록으로 둔다
  return { ...reply, references: reply.references ?? [], animals: reply.animals.map(toAnimal) }
}

/** 퍼널 기록 (POST /chat/event → 204). 화면 동작을 막지 않도록 실패는 버린다 */
export function postChatEvent(sessionId: string, turn: number, event: ChatEventName, target: string | null) {
  postJson('/chat/event', { sessionId, turn, event, target }).catch(() => {})
}

/** 마지막으로 대화한 세션 (전화 링크 이벤트를 붙일 곳). 축종별 세션은 뒤에 .dog / .cat 을 붙여 따로 둔다 */
const SESSION_KEY = 'rebom.chat.session'
export type ChatSession = { id: string; entry: ChatEntry; turn?: number }

/**
 * 대화 창(ChatDock)이 새로 뜰 때마다 새 세션. 화면에 보이는 대화와 서버가 기억하는 대화(생활 정보·이미 말한 근거)를 같게 둔다.
 * 그래서 새로고침·챗봇 없는 화면으로 이동하면 대화가 새로 시작된다(12-09: 전에는 화면은 비는데 sessionStorage 의 세션이 이어졌다).
 * 처음 연 곳(entry)도 함께 둔다. sessionStorage 에는 전화 링크 이벤트(reportTelClick)가 붙을 마지막 세션만 적는다.
 * 멍이(강아지)·냥이(고양이) 대화는 축종마다 세션을 따로 둔다(서버 chat_session.tab 도 처음 축종으로 남는다).
 */
export function chatSession(entry: ChatEntry, tab: SearchSpecies): ChatSession {
  const key = `${SESSION_KEY}.${tab}`
  const session: ChatSession = { id: crypto.randomUUID(), entry }
  try { sessionStorage.setItem(key, JSON.stringify(session)) } catch { /* 저장소를 못 쓰면 이 화면 동안만 쓴다 */ }
  return session
}

/** 마지막 턴 번호. 패널 밖(상세 화면 전화 링크)에서 보내는 이벤트도 마지막으로 대화한 세션의 그 턴에 붙인다 */
export function rememberChatTurn(session: ChatSession, tab: SearchSpecies, turn: number) {
  try {
    const value = JSON.stringify({ ...session, turn })
    sessionStorage.setItem(`${SESSION_KEY}.${tab}`, value)
    sessionStorage.setItem(SESSION_KEY, value)
  } catch { /* 저장소를 못 쓰면 기록만 빠진다 */ }
}

/** 상세 화면 전화 링크(tel_click). 챗봇과 대화한 세션에서만 보낸다(서버는 모르는 세션이면 404) */
export function reportTelClick(desertionNo: string) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(SESSION_KEY) ?? 'null') as ChatSession | null
    if (saved?.id && saved.turn) postChatEvent(saved.id, saved.turn, 'tel_click', desertionNo)
  } catch { /* 깨진 값이면 보내지 않는다 */ }
}
