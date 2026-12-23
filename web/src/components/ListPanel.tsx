import { useMemo, useState } from 'react'
import {
  formatAmount,
  formatDaysToClose,
  formatPpp,
  formatYm,
  pyeong,
  shortCategory,
} from '../lib/format'
import { CLOSING_SOON_DAYS } from '../lib/filter'
import { isAuction, type PropertyType, type VisibleAuction, type VisibleItem, type VisibleTrade } from '../types'

interface Props {
  type: PropertyType
  items: VisibleItem[]
  loading: boolean
  zoomedOut: boolean
  selectedId: string | null
  onSelect: (item: VisibleItem) => void
  onHover: (id: string | null) => void
  /** 필터가 기본값과 다를 때만 — 결과가 없을 때 바로 풀 수 있게 */
  onResetFilters?: () => void
}

const PAGE = 60

type SortDef = { id: string; label: string; cmp?: (a: VisibleItem, b: VisibleItem) => number }

const trade = (fn: (a: VisibleTrade, b: VisibleTrade) => number) => (a: VisibleItem, b: VisibleItem) =>
  isAuction(a) || isAuction(b) ? 0 : fn(a, b)
const auction = (fn: (a: VisibleAuction, b: VisibleAuction) => number) => (a: VisibleItem, b: VisibleItem) =>
  isAuction(a) && isAuction(b) ? fn(a, b) : 0

// 첫 항목은 데이터 훅이 이미 정렬해 둔 순서 그대로(cmp 없음).
const TRADE_SORTS: SortDef[] = [
  { id: 'count', label: '거래 많은 순' },
  { id: 'recent', label: '최근 거래 순', cmp: trade((a, b) => b.lastYm.localeCompare(a.lastYm) || b.filteredCount - a.filteredCount) },
  { id: 'priceDesc', label: '가격 높은 순', cmp: trade((a, b) => b.filteredMedian - a.filteredMedian) },
  { id: 'priceAsc', label: '가격 낮은 순', cmp: trade((a, b) => a.filteredMedian - b.filteredMedian) },
  { id: 'ppp', label: '평당가 높은 순', cmp: trade((a, b) => b.filteredPpp - a.filteredPpp) },
]

const AUCTION_SORTS: SortDef[] = [
  { id: 'rate', label: '최저가율 낮은 순' },
  {
    id: 'closing',
    label: '마감 임박 순',
    // 이미 마감(음수)·미상은 뒤로
    cmp: auction((a, b) => closeKey(a) - closeKey(b)),
  },
  { id: 'bidAsc', label: '최저가 낮은 순', cmp: auction((a, b) => a.minBid - b.minBid) },
  { id: 'bidDesc', label: '최저가 높은 순', cmp: auction((a, b) => b.minBid - a.minBid) },
  { id: 'fail', label: '유찰 많은 순', cmp: auction((a, b) => b.failCount - a.failCount) },
  { id: 'new', label: '신규 먼저', cmp: auction((a, b) => Number(b.isNew) - Number(a.isNew)) },
]

function closeKey(a: VisibleAuction): number {
  return a.daysToClose === null || a.daysToClose < 0 ? Number.MAX_SAFE_INTEGER : a.daysToClose
}

const UNIT_LABEL: Record<PropertyType, string> = {
  apt: '단지',
  commercial: '건물',
  land: '묶음',
  auction: '물건',
}

function TradeCard({ item }: { item: VisibleTrade }) {
  const meta = item.extra
  return (
    <>
      <div className="card-top">
        <span className="card-name">{item.name}</span>
        <span className="card-price">{formatAmount(item.filteredMedian)}</span>
      </div>
      <div className="card-sub">
        <span>
          {item.regionName} {item.umd}
        </span>
        <span>{formatPpp(item.filteredPpp)}</span>
      </div>
      <div className="card-meta">
        <span>{item.filteredCount}건</span>
        {item.kind === 'apt' && (
          <span>{item.buildYear ? `${item.buildYear}년 준공` : '준공년도 미상'}</span>
        )}
        {item.kind === 'commercial' && meta.use && <span>{meta.use}</span>}
        {item.kind === 'commercial' && meta.buildingType && <span>{meta.buildingType}</span>}
        {item.kind === 'land' && meta.jimok && <span>지목 {meta.jimok}</span>}
        {item.kind === 'land' && <span>{pyeong(item.medianArea)}평</span>}
        {meta.landUse && item.kind !== 'apt' && <span className="tag-soft">{meta.landUse}</span>}
        <span>최근 {formatYm(item.lastYm)}</span>
        {item.geo === 'approx' && (
          <span className="tag-approx" title="정밀 좌표 미확보 — 시군구 중심 근사">
            위치 근사
          </span>
        )}
      </div>
    </>
  )
}

function AuctionCard({ item }: { item: VisibleAuction }) {
  const closing = item.daysToClose !== null && item.daysToClose >= 0 && item.daysToClose <= CLOSING_SOON_DAYS
  return (
    <>
      <div className="card-top">
        <span className="card-name">
          {item.isNew && <em className="tag-new">NEW</em>}
          {item.name}
        </span>
        <span className="card-price">{formatAmount(item.minBid)}</span>
      </div>
      <div className="card-sub">
        <span>
          {item.regionName} {item.umd}
        </span>
        <span>
          {item.bidRate === null
            ? '감정가 미상'
            : item.disposal === '임대'
              ? `대부료 · 감정가의 ${Math.round(item.bidRate)}%`
              : `감정가의 ${Math.round(item.bidRate)}%`}
        </span>
      </div>
      <div className="card-meta">
        <span>{shortCategory(item.category)}</span>
        {item.failCount > 0 && <span className="tag-soft">{item.failCount}회 유찰</span>}
        <span className={closing ? 'tag-closing' : undefined}>{formatDaysToClose(item.daysToClose)}</span>
        {item.geo === 'approx' && (
          <span className="tag-approx" title="정밀 좌표 미확보 — 시군구 중심 근사">
            위치 근사
          </span>
        )}
      </div>
    </>
  )
}

export default function ListPanel({
  type,
  items,
  loading,
  zoomedOut,
  selectedId,
  onSelect,
  onHover,
  onResetFilters,
}: Props) {
  // App 이 유형별로 key 를 달아 주므로 유형이 바뀌면 정렬·펼침이 기본값으로 돌아간다.
  const sorts = type === 'auction' ? AUCTION_SORTS : TRADE_SORTS
  const [sortId, setSortId] = useState(sorts[0].id)
  const [limit, setLimit] = useState(PAGE)
  const sorted = useMemo(() => {
    const cmp = sorts.find((s) => s.id === sortId)?.cmp
    return cmp ? [...items].sort(cmp) : items
  }, [items, sorts, sortId])

  if (zoomedOut) {
    return (
      <div className="list-empty">
        <p>지도를 확대하면 개별 물건이 표시됩니다.</p>
        <p className="hint">현재는 시군구 단위 집계 마커만 보여집니다.</p>
      </div>
    )
  }
  if (loading && !items.length) return <div className="list-empty">불러오는 중…</div>
  if (!items.length) {
    return (
      <div className="list-empty">
        <p>이 영역에 조건을 만족하는 물건이 없습니다.</p>
        <p className="hint">지도를 옮기거나 필터를 완화해 보세요.</p>
        {onResetFilters && (
          <button type="button" className="list-reset" onClick={onResetFilters}>
            필터 초기화
          </button>
        )}
      </div>
    )
  }

  return (
    <>
      <div className="list-head">
        <span>
          이 영역 <b>{items.length.toLocaleString()}</b>개 {UNIT_LABEL[type]}
        </span>
        <select
          className="list-sort"
          value={sortId}
          aria-label="목록 정렬"
          onChange={(e) => {
            setSortId(e.target.value)
            setLimit(PAGE)
          }}
        >
          {sorts.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
      </div>
      <ul className="list" onMouseLeave={() => onHover(null)}>
        {sorted.slice(0, limit).map((item) => (
          <li key={item.id}>
            <button
              type="button"
              className={`card${item.id === selectedId ? ' selected' : ''}`}
              onClick={() => onSelect(item)}
              onMouseEnter={() => onHover(item.id)}
            >
              {isAuction(item) ? <AuctionCard item={item} /> : <TradeCard item={item} />}
            </button>
          </li>
        ))}
        {sorted.length > limit && (
          <li>
            <button type="button" className="list-more" onClick={() => setLimit((n) => n + PAGE)}>
              더 보기 ({limit.toLocaleString()} / {sorted.length.toLocaleString()})
            </button>
          </li>
        )}
      </ul>
    </>
  )
}
