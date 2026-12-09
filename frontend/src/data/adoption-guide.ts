/**
 * 입양 절차 안내 화면 문구. 국가동물보호정보시스템 '입양 안내'를 참고해 우리 말로 새로 썼습니다.
 * 원문 문장·자료는 옮기지 않습니다. 외부 링크는 docs/front_fix_v2_20261123.md 2장 표에서 허용한 곳만 붙입니다
 * (지금은 동물사랑배움터 입양 전 교육 두 과정).
 *
 * 문구는 adoption-guide.json 에 두고, 챗봇 서버가 같은 파일의 사본(src/rebom/serving/chat/data/adoption_guide.json)으로
 * 입양 절차 질문에 답한다. 고치면 두 파일을 같이 고친다(tests/test_chat_adoption.py 가 같은지 확인).
 */
import guide from './adoption-guide.json'

/** 단계 설명 아래 안내. action.target 이 '/'로 시작하면 페이지 이동, 아니면 같은 화면의 id 로 이동 */
export type AdoptionStep = {
  title: string
  text: string
  detail: string
  tip: string
  note?: string
  list?: { title: string; items: string[] }
  action?: { label: string; target: string }
  /** 새 탭으로 여는 외부 자료 */
  links?: { label: string; href: string }[]
}

export const adoptionSteps: AdoptionStep[] = guide.steps
export const adoptionFaqs: [question: string, answer: string][] = guide.faqs.map(f => [f.question, f.answer])
export const visitChecklistItems: string[] = guide.visitChecklist

/** 운영팀이 확인한 입양 행사. 출처(어디서 확인했는지)와 확인일을 꼭 적습니다. 지금은 등록된 행사가 없습니다. */
export type AdoptionEvent = { title: string; start: string; end: string; sido: string; sigungu: string | null; place: string; host: string; checkedFrom: string; checkedAt: string }
export const adoptionEvents: AdoptionEvent[] = []
