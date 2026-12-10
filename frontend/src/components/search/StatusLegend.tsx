/** '공고 중'과 '입양 가능' 표시의 뜻(12-08). 카드의 상태 표시와 같은 모양으로 보여 줍니다 */
export function StatusLegend({ className = 'status-legend' }: { className?: string }) {
  return <p className={className}>
    <span><b className="status-badge inline pending">가족 찾는 중</b>원래 가족을 찾는 기간이에요. 상담은 할 수 있어요.</span>
    <span><b className="status-badge inline">입양 가능</b>공고가 끝나 입양을 진행할 수 있어요.</span>
  </p>
}

/** 카드의 상태 표시에 마우스를 올렸을 때 보일 설명 */
export const STATUS_HINT = {
  pending: '원래 가족을 찾는 공고 기간이에요. 아직 입양을 확정할 수 없고 상담은 할 수 있어요.',
  available: '공고가 끝나 입양을 진행할 수 있어요. 방문 전 보호소에 꼭 확인해 주세요.',
} as const
