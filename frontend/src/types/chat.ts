import type { Animal } from './animal'
import type { SearchSpecies } from './filters'
import type { RewriteConditions } from './rewrite'

/** 챗봇 API `POST /chat` (src/rebom/serving/chat/api.py) */
export type ChatIntent = 'search' | 'explain' | 'notice' | 'breed' | 'adopt' | 'stats' | 'out_of_scope'
/** 문장의 근거 종류. 코드가 근거 ID 로 정한다(AI 판단 > 품종 자료 > 검색 유사도 > 공고). 출처는 문장이 아니라 이 배지로만 알린다 */
export type ChatLabel = '공고' | 'AI 판단(사진)' | 'AI 판단(공고 글)' | 'AI 판단(사진·공고 글)' | '품종 자료' | '검색 유사도' | '입양 안내' | '보호 현황'
export type ChatFallback = 'route_error' | 'answer_error' | 'no_evidence' | 'out_of_scope' | 'no_focus' | 'no_breed' | 'turn_limit'
/** 세션을 처음 연 곳: 검색 화면의 패널 버튼 / 상세 화면 */
export type ChatEntry = 'panel' | 'detail'
export type ChatEventName = 'card_open' | 'suggestion_click' | 'tel_click' | 'panel_close'

/** topic: 품종 자료 문장의 주제(원산지·품종 정보·품종 크기·품종 성격·품종 특징·품종 역사·품종 건강·안내). 있으면 배지에 label 대신 보인다 */
export type ChatSentence = { text: string; evidence: string[]; label: ChatLabel; topic?: string | null }
/** 'AI 판단' 칸 한 줄. 태깅 AI 가 공고 사진·글을 보고 미리 정리한 값으로, 챗봇 답과 별개다 */
export type ChatAiNote = {
  /** 카드 번호(1..5). 열린 공고 하나에 대한 답이면 null */
  animal: number | null
  basis: '사진' | '공고 글'
  items: string[]
}
/** 답에 쓴 품종 자료의 출처 (FCI 품종 표준 · 국립축산과학원 · 국가유산청 · Wikidata · Re:봄 보호 공고 · 고양이: FIFe · CFA · OMIA) */
/** note: 출처와 함께 보일 설명(예: 미국 조사라 국내와 다를 수 있음). 없으면 키가 빠진다 */
export type ChatReference = { label: string; url: string | null; note?: string }
/** 선택 카드. 누르면 message 를 suggestionId 와 함께 보낸다 */
/** href 가 있으면 누를 때 message 를 보내지 않고 그 화면으로 간다(입양 안내 단계 /guide?step=3) */
export type ChatSuggestion = { id: string; label: string; message: string; href?: string }

export type ChatRequest = {
  sessionId: string
  message: string
  entry: ChatEntry
  tab: SearchSpecies | null
  focusDesertionNo: string | null
  suggestionId: string | null
  /** 지금 왼쪽 목록에 적용된 조건·문장. 서버는 이것을 직전 조건으로 쓴다 */
  conditions: RewriteConditions
  restText: string
}

export type ChatReply = {
  turn: number
  intent: ChatIntent
  sentences: ChatSentence[]
  /** 품종 자료를 쓴 답이면 출처. 없으면 빈 목록 */
  references: ChatReference[]
  /** 대화로 찾기(search)일 때 최대 5마리. 근거 접두어 a1..a5 순서 */
  animals: Animal[]
  /** 챗봇 답과 떼어 보이는 AI 판단 값 */
  aiNotes: ChatAiNote[]
  /** 지금 적용 중인 조건 전체(누적). 왼쪽 목록에 그대로 적용한다 */
  conditions: RewriteConditions
  /** 조건으로 뽑고 남은 문장. 왼쪽 목록의 글 검색에 쓴다 */
  restText: string
  suggestions: ChatSuggestion[]
  fallback: ChatFallback | null
}

/** 패널에 쌓이는 말풍선. 뒤에 붙기만 하므로 순번을 key 로 쓴다 */
export type ChatMessage =
  | { kind: 'user'; text: string }
  | { kind: 'bot'; reply: ChatReply }
  | { kind: 'error'; text: string }
