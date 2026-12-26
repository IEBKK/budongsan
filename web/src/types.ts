export type PropertyType = 'apt' | 'commercial' | 'land' | 'auction'
export type TradeType = Exclude<PropertyType, 'auction'>
/** 탭 = 물건 유형 + 수익 스크리너 */
export type TabId = PropertyType | 'screener' | 'coach' | 'performance' | 'trend'

export interface ScreenerUrgentRow {
  kind: TradeType
  kindLabel: string
  region: string
  umd: string
  complex: string
  area: number
  amount: number
  median: number
  drop: number
  dealtAt: string
  floor: number | null
  sampleN: number
  lat: number
  lng: number
  tags: string[]
}

export interface ScreenerAuctionRow {
  score: number
  id: string
  name: string
  category: string
  region: string
  umd: string
  minBid: number
  appraisal: number
  bidRate: number
  failCount: number
  closeAt: string
  days: number | null
  status: string
  liquidity: number
  tags: string[]
  mgmtNo: string
  lat: number
  lng: number
  bundle: number
}

export interface PickProfit {
  scenarios: [string, string, string, string][] // 시나리오, 매도 가정, 세전 차익, 수익률
  costs: [string, string][]
  assumptions: string[]
}

export interface PickComps {
  title: string
  headers: string[]
  rows: string[][] // 마지막 열이 '이번 거래'면 강조 표시
}

export interface PickAnalysis {
  factors: [string, string, string][]
  evidence: [string, string][]
  comps?: PickComps | null
  profit?: PickProfit
  risks?: [string, string, string][] // 항목, 높음|중간|낮음, 설명
  checklist: string[]
  verdict: string
}

export interface DailyPick {
  kind: PropertyType
  kindLabel: string
  tab: PropertyType
  title: string
  sub: string
  headline: string
  metrics: [string, string][]
  reason: string
  analysis?: PickAnalysis
  tags: string[]
  lat: number
  lng: number
}

export interface CoachStep {
  title: string
  body: string[]
  point?: string
  widget?: string // metrics | funding | scenarios | risks | plan
}

export interface Coach {
  pickKind: PropertyType
  date: string
  headline: string
  intro: string[]
  steps: CoachStep[]
  plan: [string, string][]
}

export interface ScreenerFile {
  generatedAt: string
  dailyPicks?: DailyPick[]
  coach?: Coach | null
  urgentTotal: number
  urgentByKind: Partial<Record<TradeType, number>>
  auctionEligible: number
  urgent: ScreenerUrgentRow[]
  auctionTop: ScreenerAuctionRow[]
  method: string
}

export interface Meta {
  generatedAt: string
  dataAsOf: string
  months: string[]
  source: string
  mock: boolean
  regionCount: number
  dealCount: number
  dealCountByType: Partial<Record<TradeType, number>>
  auction: AuctionSummary | null
  failedRegions: string[]
  /** 오늘 갱신되지 못한(또는 없는) 지역 파일 수 — 권역 분할 수집의 구멍 감지용 */
  staleCount?: number
  geocode: { cached: number; lookups: number; approximated: number; pendingExact: number; retried?: number; promoted?: number }
  types: Record<PropertyType, boolean>
}

export interface AuctionSummary {
  count: number
  newCount: number
  avgBidRate: number | null
  medianBidRate: number | null
  avgFailCount: number
}

export interface MonthlyPoint {
  ym: string
  count: number
  pricePerPyeong: number
}

export interface RegionSummary {
  code: string
  sido: string
  name: string
  lat: number
  lng: number
  complexCount: number
  dealCount: number
  pricePerPyeong: number
  medianAmount: number
  momPct: number | null
  monthly: MonthlyPoint[]
}

export interface AreaStat {
  label: string
  areaM2: number
  pyeong: number
  count: number
  medianAmount: number
  minAmount: number
  maxAmount: number
  pricePerPyeong: number
}

export interface Deal {
  ym: string
  day: number
  amount: number
  area: number
  floor: number | null
  /** 토지 전용: 지분거래 구분 */
  share?: string
}

/** 유형별 고유 항목. 상가=use/buildingType/landUse/plottageAr, 토지=jimok/landUse */
export interface TradeExtra {
  use?: string
  buildingType?: string
  landUse?: string
  plottageAr?: number
  jimok?: string
  shareType?: string
  dong?: string
}

/** 아파트·상가·토지 공통. 지도 마커 1개 = 이 항목 1개 */
export interface TradeItem {
  kind: TradeType
  id: string
  name: string
  umd: string
  jibun: string
  roadName: string
  buildYear: number | null
  lat: number
  lng: number
  geo: 'exact' | 'approx'
  dealCount: number
  medianAmount: number
  minAmount: number
  maxAmount: number
  pricePerPyeong: number
  lastYm: string
  medianArea: number
  minArea: number
  maxArea: number
  extra: TradeExtra
  areas: AreaStat[]
  series: MonthlyPoint[]
  deals: Deal[]
}

export interface TradeFile {
  kind: TradeType
  code: string
  name: string
  months: string[]
  generatedAt: string
  items: TradeItem[]
}

/** 온비드 공매 물건. 법원경매는 미포함 (PRD 3.2-D Phase 1) */
export interface AuctionItem {
  kind: 'auction'
  id: string
  key: string
  name: string
  category: string
  address: string
  regionCode: string
  regionName: string
  umd: string
  lat: number
  lng: number
  geo: 'exact' | 'approx'
  /** 만원 단위 */
  minBid: number
  appraisal: number
  /** 최저가 / 감정가 (%) */
  bidRate: number | null
  failCount: number
  /** 이 물건에 잡힌 입찰 회차(공매조건) 수 — 대표 회차 1건만 표시된다 */
  roundCount?: number
  beginAt: string
  closeAt: string
  status: string
  disposal: string
  bidMethod: string
  institution: string
  firstSeen: string
  isNew: boolean
  extra: { roadAddress?: string; feeRate?: number; mgmtNo?: string }
}

/** auction/index.json — 공매 머리 정보 + 시도별 파일 목록 */
export interface AuctionIndex {
  kind: 'auction'
  source: string
  scope: string
  generatedAt: string
  summary: AuctionSummary
  outOfScopeCount: number
  count: number
  shards: AuctionShardInfo[]
}

export interface AuctionShardInfo {
  /** 시도 코드 2자리 — auction/{k}.json */
  k: string
  /** 물건 수 */
  n: number
  /** 물건 좌표 경계상자 [남, 서, 북, 동] */
  b: [number, number, number, number]
}

/** auction/{시도}.json */
export interface AuctionShard {
  items: AuctionItem[]
}

/** 필터가 반영되어 실제로 지도·리스트에 그려지는 항목 */
export interface VisibleTrade extends TradeItem {
  regionCode: string
  regionName: string
  filteredCount: number
  filteredMedian: number
  filteredPpp: number
}

export interface VisibleAuction extends AuctionItem {
  /** 마감까지 남은 일수. 지난 물건은 음수 */
  daysToClose: number | null
}

export type VisibleItem = VisibleTrade | VisibleAuction

export function isAuction(item: VisibleItem): item is VisibleAuction {
  return item.kind === 'auction'
}

export type AuctionStatusFilter = 'all' | 'recommend' | 'biddable' | 'new' | 'closing'

export interface Filters {
  /** 실거래 3종: 최근 N개월 */
  months: number
  /** 실거래=거래가, 경매=최저입찰가 (만원) */
  minAmount: number | null
  maxAmount: number | null
  /** 실거래 전용 (m2) */
  minArea: number | null
  maxArea: number | null
  /** 경매 전용 */
  auctionStatus: AuctionStatusFilter
  maxBidRate: number | null
  minFailCount: number | null
}

/** search/{시도}.json — 시군구 묶음, 항목은 [id, 단지명, 읍면동, 위도, 경도] */
export interface SearchShard {
  regions: { c: string; r: string; items: [string, string, string, number, number][] }[]
}

/** search/index.json — 시도별 파일 목록 */
export interface SearchManifest {
  count: number
  shards: { k: string; n: number }[]
}

export interface SearchItem {
  i: string
  n: string
  a: string
  c: string
  y: number
  x: number
}

// ── 추천 실적 (performance.json) ─────────────────────────
export type PickOutcome =
  | 'pending' | 'confirmed' | 'weak' | 'refuted' | 'cancelled'
  | 'open' | 'closed' | 'withdrawn'

export interface UrgentOutcomeStats {
  n: number
  judged: number
  confirmed: number
  weak: number
  refuted: number
  cancelled: number
  pending: number
  confirmRate: number | null
  holdRate: number | null
  medianRetention: number | null
}

export interface PerformancePick {
  id: string
  date: string
  kind: 'apt' | 'commercial' | 'land' | 'auction'
  kindLabel: string
  title: string
  sub: string
  lat: number
  lng: number
  coach: boolean
  headline: string
  status: PickOutcome
  statusLabel: string
  // 급매
  followN?: number
  followMedian?: number
  premium?: number
  vsRef?: number
  retention?: number
  pickValue?: number
  refValue?: number
  unit?: string
  amount?: number
  median?: number
  dealtAt?: string
  // 공매
  mgmtNo?: string
  pickBid?: number
  pickRate?: number | null
  lastBid?: number
  lastRate?: number | null
  extraFails?: number
  closeAt?: string
  goneAt?: string | null
  lastStatus?: string
  days?: number
  trail?: [string, number, number][]
}

export interface PerformanceMonth {
  ym: string
  picks: number
  confirmed: number
  weak: number
  refuted: number
  cancelled: number
  pending: number
  open: number
  closed: number
  withdrawn: number
}

export interface PerformanceFile {
  generatedAt: string
  since: string | null
  total: number
  byKind: Record<'apt' | 'commercial' | 'land' | 'auction', number>
  coachN: number
  urgent: UrgentOutcomeStats & { byKind: Record<'apt' | 'commercial' | 'land', UrgentOutcomeStats> }
  coach: UrgentOutcomeStats
  auction: {
    n: number
    open: number
    closed: number
    withdrawn: number
    avgExtraFails: number | null
    medianDaysToClose: number | null
    avgPickRate: number | null
    avgLastRate: number | null
  }
  monthly: PerformanceMonth[]
  picks: PerformancePick[]
  method: { confirmRetention: number; minFollow: number; urgentTrackDays: number; auctionTrackDays: number }
}

// ── 동향·전망 (trend.json) ─────────────────────────────────
export type TrendTier = 'strong' | 'up' | 'neutral' | 'weak' | 'down'

export interface TrendNationMonth {
  ym: string
  provisional: boolean
  index: number
  chg?: number | null
  cells?: number
  upShare?: number | null
  apt: { count: number }
  commercial: { count: number }
  land: { count: number }
}

export interface TrendSido {
  sido: string
  regions: number
  chg3: number | null
  lastChg: number | null
  cells: number
  upShare: number | null
  volChg: number | null
  avgScore: number | null
  strong: number
  count: number
}

export interface TrendRegionMonth {
  ym: string
  chg: number | null
  cells: number
  count: number
}

export interface TrendRegion {
  code: string
  sido: string
  name: string
  lat: number
  lng: number
  monthly: TrendRegionMonth[]
  chg3: number | null
  lastChg: number | null
  lastCells: number
  volChg: number | null
  score: number | null
  rank: number | null
  tier: TrendTier | null
  own: number | null
  nbr: number | null
  nbrCount: number
}

export interface TrendTrack {
  signalYm: string
  targetYm: string
  provisional: boolean
  pending: boolean
  regions: number
  top: string[]
  n?: number
  topN?: number
  topUp?: number
  botUp?: number
  allUp?: number
  topMedian?: number
  botMedian?: number
  allMedian?: number
  ic?: number | null
}

export interface TrendFile {
  generatedAt: string
  signalMonth: string
  targetMonth: string
  provisionalFrom: string
  months: string[]
  recent: string[]
  nation: TrendNationMonth[]
  sido: TrendSido[]
  regions: TrendRegion[]
  track: TrendTrack[]
  backtest: {
    tests: number
    finalOnly: boolean
    topUp: number | null
    botUp: number | null
    allUp: number | null
    topMedian: number | null
    botMedian: number | null
    ic: number | null
  }
  method: { price: string; aggregate: string; score: string; minCells: number; neighborKm: number }
}
