import type {
  AuctionItem,
  Deal,
  Filters,
  PropertyType,
  RegionSummary,
  TradeItem,
  VisibleAuction,
  VisibleTrade,
} from '../types'

export const DEFAULT_FILTERS: Filters = {
  months: 12,
  minAmount: null,
  maxAmount: null,
  minArea: null,
  maxArea: null,
  // 경매·공매 탭 기본값: 입찰 가능하고 수익 여지가 있는 물건만 (전체는 드롭다운에서 선택)
  auctionStatus: 'recommend',
  maxBidRate: null,
  minFailCount: null,
}

/** 이 유형 화면에서 의미 있는 조건이 모두 기본값인지 — '필터 초기화' 버튼 노출 기준 */
export function isDefaultFilters(f: Filters, type: PropertyType): boolean {
  const d = DEFAULT_FILTERS
  if (f.minAmount !== d.minAmount || f.maxAmount !== d.maxAmount) return false
  if (type === 'auction') {
    return f.auctionStatus === d.auctionStatus && f.maxBidRate === d.maxBidRate && f.minFailCount === d.minFailCount
  }
  return f.months === d.months && f.minArea === d.minArea && f.maxArea === d.maxArea
}

/** 유형을 바꿀 때 가격·면적 조건은 단위가 달라 의미가 없으므로 초기화한다. */
export function resetForType(f: Filters): Filters {
  return { ...DEFAULT_FILTERS, months: f.months }
}

/** 최근 n개월 컷오프(YYYYMM). 데이터가 더 짧으면 자연스럽게 전체가 통과한다. */
export function cutoffYm(months: number, now = new Date()): string {
  const d = new Date(now.getFullYear(), now.getMonth() - (months - 1), 1)
  return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}`
}

function matches(deal: Deal, f: Filters, cutoff: string): boolean {
  if (deal.ym < cutoff) return false
  if (f.minAmount !== null && deal.amount < f.minAmount) return false
  if (f.maxAmount !== null && deal.amount > f.maxAmount) return false
  if (f.minArea !== null && deal.area < f.minArea) return false
  if (f.maxArea !== null && deal.area > f.maxArea) return false
  return true
}

function median(nums: number[]): number {
  if (!nums.length) return 0
  const s = [...nums].sort((a, b) => a - b)
  const mid = s.length >> 1
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2
}

export function isDefaultTradeFilter(f: Filters): boolean {
  return (
    f.minAmount === null &&
    f.maxAmount === null &&
    f.minArea === null &&
    f.maxArea === null &&
    f.months >= 12
  )
}

/**
 * 항목의 거래 목록에 필터를 적용하고, 통과한 거래만으로 통계를 다시 계산한다.
 * 통과 거래가 없으면 null — 지도와 리스트 양쪽에서 사라진다.
 */
export function applyTradeFilters(
  item: TradeItem,
  region: Pick<RegionSummary, 'code' | 'name'>,
  f: Filters,
  cutoff: string,
): VisibleTrade | null {
  if (isDefaultTradeFilter(f)) {
    return {
      ...item,
      regionCode: region.code,
      regionName: region.name,
      filteredCount: item.dealCount,
      filteredMedian: item.medianAmount,
      filteredPpp: item.pricePerPyeong,
    }
  }
  const kept = item.deals.filter((d) => matches(d, f, cutoff))
  if (!kept.length) return null
  return {
    ...item,
    regionCode: region.code,
    regionName: region.name,
    filteredCount: kept.length,
    filteredMedian: Math.round(median(kept.map((d) => d.amount))),
    filteredPpp: Math.round(median(kept.map((d) => d.amount / (d.area / 3.3058))) * 10) / 10,
  }
}

const DAY_MS = 86_400_000

export function daysUntil(iso: string, now = new Date()): number | null {
  if (!iso) return null
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return null
  return Math.ceil((t - now.getTime()) / DAY_MS)
}

/** 마감 임박 기준 — 입찰 준비 시간을 감안해 7일 */
export const CLOSING_SOON_DAYS = 7

export function applyAuctionFilters(
  item: AuctionItem,
  f: Filters,
  now = new Date(),
): VisibleAuction | null {
  if (f.minAmount !== null && item.minBid < f.minAmount) return null
  if (f.maxAmount !== null && item.minBid > f.maxAmount) return null
  if (f.maxBidRate !== null && (item.bidRate === null || item.bidRate > f.maxBidRate)) return null
  if (f.minFailCount !== null && item.failCount < f.minFailCount) return null

  const daysToClose = daysUntil(item.closeAt, now)
  // 입찰 가능: 마감 전이거나, 마감 후에도 수의계약이 열려 있는 물건
  const biddable =
    (daysToClose !== null && daysToClose >= 0) || item.status.includes('수의계약')
  if (f.auctionStatus === 'new' && !item.isNew) return null
  if (f.auctionStatus === 'biddable' && !biddable) return null
  if (f.auctionStatus === 'recommend') {
    // 수익 후보: 입찰 가능한 매각 물건 중 감정가 대비 5~80% 할인 구간.
    // 5% 미만 극한 유찰은 권리하자·특수물건 가능성이 커서 기본 추천에서 제외한다.
    const profitable =
      item.disposal === '매각' &&
      item.bidRate !== null &&
      item.bidRate >= 5 &&
      item.bidRate <= 80
    if (!biddable || !profitable) return null
  }
  if (
    f.auctionStatus === 'closing' &&
    (daysToClose === null || daysToClose < 0 || daysToClose > CLOSING_SOON_DAYS)
  ) {
    return null
  }
  return { ...item, daysToClose }
}
