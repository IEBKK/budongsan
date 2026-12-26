import { useEffect, useMemo, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { fetchTrend } from '../lib/api'
import type { PropertyType, TrendFile, TrendRegion, TrendTier } from '../types'

// 한국 시세 표기 관례: 상승 빨강 · 하락 파랑. 색은 화살표·막대에만 쓰고 숫자는 본문 색으로 둔다.
const UP = '#ec4647'
const DOWN = '#257de0'
const SERIES = '#257de0'

const TIER: Record<TrendTier, { label: string; color: string }> = {
  strong: { label: '강한 상승 신호', color: '#ec4647' },
  up: { label: '상승 신호', color: '#f59a9a' },
  neutral: { label: '중립', color: '#c2c2c2' },
  weak: { label: '약세 신호', color: '#84b9f3' },
  down: { label: '하락 신호', color: '#257de0' },
}

const SORTS = [
  { id: 'score', label: '상승 신호 높은 순' },
  { id: 'scoreAsc', label: '상승 신호 낮은 순' },
  { id: 'chg3', label: '최근 3개월 상승률 순' },
  { id: 'chg3Asc', label: '최근 3개월 하락률 순' },
  { id: 'vol', label: '거래량 증가 순' },
] as const
type SortId = (typeof SORTS)[number]['id']

const PAGE = 30

function monthLabel(ym: string): string {
  return `${Number(ym.slice(4, 6))}월`
}

function ymLabel(ym: string): string {
  return `${ym.slice(2, 4)}.${ym.slice(4, 6)}`
}

/** ▲1.23% / ▼0.40% / 0.00% — 기호가 방향을 전하므로 색 없이도 읽힌다 */
function Delta({ v, digits = 2 }: { v: number | null | undefined; digits?: number }) {
  if (v == null) return <span className="tr-na">—</span>
  const up = v > 0
  const down = v < 0
  return (
    <span className="tr-delta">
      {(up || down) && (
        <i style={{ color: up ? UP : DOWN }} aria-hidden>
          {up ? '▲' : '▼'}
        </i>
      )}
      {up ? '+' : down ? '−' : ''}
      {Math.abs(v).toFixed(digits)}%
    </span>
  )
}

function TierBadge({ t }: { t: TrendTier | null }) {
  if (!t) return <span className="perf-badge st-pending">표본 부족</span>
  return (
    <span className="perf-badge">
      <i style={{ background: TIER[t].color }} aria-hidden />
      {TIER[t].label}
    </span>
  )
}

/** 가운데 0 기준의 발산 막대 — 표 안에서 크기를 비교하는 용도 */
function DivBar({ v, max }: { v: number | null; max: number }) {
  if (v == null || max <= 0) return <span className="tr-divbar" />
  const w = Math.min(50, (Math.abs(v) / max) * 50)
  return (
    <span className="tr-divbar" aria-hidden>
      <i
        style={{
          width: `${w}%`,
          left: v >= 0 ? '50%' : `${50 - w}%`,
          background: v >= 0 ? UP : DOWN,
        }}
      />
    </span>
  )
}

function RegionDetail({ r, prov }: { r: TrendRegion; prov: string }) {
  return (
    <div className="tr-detail">
      <table>
        <thead>
          <tr>
            <th>월</th>
            {r.monthly.map((m) => (
              <th key={m.ym} className="num">
                {monthLabel(m.ym)}
                {m.ym >= prov && <small> 잠정</small>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>동일 단지 변동</td>
            {r.monthly.map((m, i) => (
              <td key={m.ym} className="num">
                {i === 0 && m.chg == null ? '기준' : <Delta v={m.chg} />}
              </td>
            ))}
          </tr>
          <tr>
            <td>비교 칸 수</td>
            {r.monthly.map((m, i) => (
              <td key={m.ym} className="num">
                {i === 0 && !m.cells ? '' : m.cells}
              </td>
            ))}
          </tr>
          <tr>
            <td>아파트 거래</td>
            {r.monthly.map((m) => (
              <td key={m.ym} className="num">
                {m.count.toLocaleString()}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
      {r.score != null && (
        <p className="tr-why">
          점수 {r.score.toFixed(0)} = 자체 2개월 변동 <Delta v={r.own} /> · 반경 25km 이웃 {r.nbrCount}곳 중위{' '}
          <Delta v={r.nbr} />
        </p>
      )}
    </div>
  )
}

export default function TrendPanel({
  onLocate,
}: {
  onLocate: (lat: number, lng: number, tab: PropertyType, label?: string, zoom?: number) => void
}) {
  const [data, setData] = useState<TrendFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sido, setSido] = useState('all')
  const [sort, setSort] = useState<SortId>('score')
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const [limit, setLimit] = useState(PAGE)

  useEffect(() => {
    fetchTrend()
      .then(setData)
      .catch(() => setError('동향 분석 자료가 아직 없습니다. 다음 자동 수집 뒤에 생성됩니다.'))
  }, [])

  const nationChart = useMemo(() => {
    if (!data) return []
    // 잠정 구간은 점선으로 이어 그리기 위해 경계 달을 두 계열 모두에 넣는다.
    const firstProv = data.nation.findIndex((n) => n.provisional)
    return data.nation.map((n, i) => ({
      label: monthLabel(n.ym),
      ym: n.ym,
      chg: n.chg,
      upShare: n.upShare,
      apt: n.apt.count,
      commercial: n.commercial.count,
      land: n.land.count,
      solid: firstProv < 0 || i < firstProv ? n.index : undefined,
      dashed: firstProv >= 0 && i >= Math.max(0, firstProv - 1) ? n.index : undefined,
      provisional: n.provisional,
    }))
  }, [data])

  const rows = useMemo(() => {
    if (!data) return []
    const q = query.replace(/\s+/g, '')
    const list = data.regions.filter(
      (r) =>
        (sido === 'all' || r.sido === sido) &&
        (!q || `${r.sido}${r.name}`.replace(/\s+/g, '').includes(q)),
    )
    const val = (r: TrendRegion): number | null =>
      sort === 'score' || sort === 'scoreAsc'
        ? r.score
        : sort === 'chg3' || sort === 'chg3Asc'
          ? r.chg3
          : r.volChg
    const asc = sort === 'scoreAsc' || sort === 'chg3Asc'
    return [...list].sort((a, b) => {
      const va = val(a)
      const vb = val(b)
      if (va == null && vb == null) return a.name.localeCompare(b.name)
      if (va == null) return 1
      if (vb == null) return -1
      return asc ? va - vb : vb - va
    })
  }, [data, sido, sort, query])

  if (error) return <div className="screener"><p className="scr-loading">{error}</p></div>
  if (!data) return <div className="screener"><p className="scr-loading">동향 분석 불러오는 중…</p></div>

  const prov = data.provisionalFrom
  const done = data.nation.filter((n) => n.chg != null && !n.provisional)
  const lastDone = done[done.length - 1]
  const latest = data.nation[data.nation.length - 1]
  const recentChg = data.recent.length
    ? data.recent.reduce((acc, ym) => {
        const n = data.nation.find((x) => x.ym === ym)
        return acc * (1 + (n?.chg ?? 0) / 100)
      }, 1)
    : null
  const sigNation = data.nation.find((n) => n.ym === data.signalMonth)
  const prevNation = data.nation.find((_n, i) => data.nation[i + 1]?.ym === data.signalMonth)
  const volChg =
    sigNation && prevNation && prevNation.apt.count
      ? (sigNation.apt.count / prevNation.apt.count - 1) * 100
      : null
  const bt = data.backtest
  const scored = data.regions.filter((r) => r.score != null)
  const top = [...scored].sort((a, b) => (b.score ?? 0) - (a.score ?? 0)).slice(0, 10)
  const sidoMax = Math.max(0.01, ...data.sido.map((s) => Math.abs(s.chg3 ?? 0)))
  const sidos = [...new Set(data.regions.map((r) => r.sido))].sort()
  const chgMax = Math.max(0.01, ...rows.map((r) => Math.abs(r.chg3 ?? 0)))

  const idx = data.nation.map((n) => n.index)
  // 지수 축은 정수 눈금으로 — 최소·최대를 0.5 바깥쪽 정수까지 넓힌다.
  const indexDomain: [number, number] = [Math.floor(Math.min(...idx) - 0.5), Math.ceil(Math.max(...idx) + 0.5)]

  const locate = (r: TrendRegion) => onLocate(r.lat, r.lng, 'apt', `${r.name} 동향`, 12)

  return (
    <div className="screener perf trend">
      <section className="scr-section">
        <div className="scr-head">
          <h2>부동산 동향</h2>
          <span className="perf-since">
            {ymLabel(data.months[0])} ~ {ymLabel(data.months[data.months.length - 1])} · {data.generatedAt} 기준
          </span>
        </div>
        <p className="scr-note">
          국토부 실거래가를 매일 모아, 같은 아파트 단지·같은 전용면적끼리 달마다 가격을 비교해 동향을 계산합니다.
          평균 시세처럼 '그 달 어떤 단지가 팔렸나'에 흔들리지 않습니다. {monthLabel(prov)} 이후는 신고 기한(계약 후
          30일)이 지나지 않아 바뀔 수 있는 잠정치입니다.
        </p>
        <div className="scr-stats perf-stats">
          <div>
            <b>
              <Delta v={lastDone?.chg} />
            </b>
            <span>{lastDone ? `${monthLabel(lastDone.ym)} 전국 아파트 (확정에 가까운 최근 달)` : '확정된 달 없음'}</span>
          </div>
          <div>
            <b>{recentChg != null ? <Delta v={(recentChg - 1) * 100} /> : '—'}</b>
            <span>
              최근 3개월 누적 ({data.recent.map(monthLabel).join('·')})
            </span>
          </div>
          <div>
            <b>{sigNation?.upShare != null ? `${sigNation.upShare.toFixed(0)}%` : '—'}</b>
            <span>{monthLabel(data.signalMonth)}에 오른 시군구 비율</span>
          </div>
          <div>
            <b>
              <Delta v={volChg} digits={1} />
            </b>
            <span>{monthLabel(data.signalMonth)} 아파트 거래량 (전월 대비)</span>
          </div>
          <div>
            <b>
              <Delta v={latest?.chg} />
            </b>
            <span>{latest ? `${monthLabel(latest.ym)} 잠정 (신고 진행 중)` : ''}</span>
          </div>
        </div>
      </section>

      <section className="scr-section perf-charts">
        <figure className="perf-chart">
          <figcaption>전국 아파트 가격 지수 ({monthLabel(data.months[0])} = 100, 점선은 잠정)</figcaption>
          <ResponsiveContainer width="100%" height={210}>
            <LineChart data={nationChart} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
              <CartesianGrid vertical={false} stroke="#e7e7e7" />
              <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: '#c2c2c2' }} tick={{ fontSize: 12, fill: '#5b6370' }} />
              <YAxis
                domain={indexDomain}
                tickCount={5}
                allowDecimals
                tickFormatter={(v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1))}
                tickLine={false}
                axisLine={false}
                tick={{ fontSize: 11, fill: '#5b6370' }}
              />
              <Tooltip
                contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
                formatter={(v: number, name: string, item: { payload?: { chg?: number | null; provisional?: boolean } }) => {
                  if (name === 'dashed' && !item.payload?.provisional) return [null, null]
                  const c = item.payload?.chg
                  return [
                    `${v.toFixed(2)}${c != null ? ` (전월 ${c > 0 ? '+' : ''}${c.toFixed(2)}%)` : ''}${item.payload?.provisional ? ' · 잠정' : ''}`,
                    '지수',
                  ]
                }}
              />
              <Line type="linear" dataKey="solid" stroke={SERIES} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, fill: '#fff' }} isAnimationActive={false} connectNulls={false} />
              <Line type="linear" dataKey="dashed" stroke={SERIES} strokeWidth={2} strokeDasharray="5 4" dot={{ r: 4, strokeWidth: 2, fill: '#fff' }} isAnimationActive={false} connectNulls={false} />
            </LineChart>
          </ResponsiveContainer>
        </figure>
        <figure className="perf-chart">
          <figcaption>월별 아파트 거래량 (최근 달은 신고 진행 중)</figcaption>
          <ResponsiveContainer width="100%" height={210}>
            <BarChart data={nationChart} margin={{ top: 8, right: 8, bottom: 0, left: -6 }} barCategoryGap="30%">
              <CartesianGrid vertical={false} stroke="#e7e7e7" />
              <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: '#c2c2c2' }} tick={{ fontSize: 12, fill: '#5b6370' }} />
              <YAxis
                tickFormatter={(v: number) => (v >= 10000 ? `${Number((v / 10000).toFixed(1))}만` : v.toLocaleString())}
                tickLine={false}
                axisLine={false}
                tick={{ fontSize: 11, fill: '#5b6370' }}
              />
              <Tooltip
                cursor={{ fill: 'rgba(37,99,235,.06)' }}
                contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
                formatter={(v: number, _n: string, item: { payload?: { commercial?: number; land?: number; provisional?: boolean } }) => [
                  `${v.toLocaleString()}건 (상가 ${item.payload?.commercial?.toLocaleString()} · 토지 ${item.payload?.land?.toLocaleString()})${item.payload?.provisional ? ' · 잠정' : ''}`,
                  '아파트',
                ]}
              />
              <Bar dataKey="apt" fill={SERIES} radius={[4, 4, 0, 0]} maxBarSize={44} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </figure>
      </section>

      <section className="scr-section">
        <div className="scr-head">
          <h2>시도별 동향</h2>
          <span className="perf-since">최근 3개월 = {data.recent.map(monthLabel).join('·')}</span>
        </div>
        <div className="scr-tblwrap">
          <table className="perf-kinds tr-sido">
            <thead>
              <tr>
                <th>시도</th>
                <th className="num">최근 3개월</th>
                <th aria-label="막대" />
                <th className="num">{monthLabel(data.signalMonth)}</th>
                <th className="num">오른 시군구</th>
                <th className="num">거래량 변화</th>
                <th className="num">강한 상승 신호</th>
              </tr>
            </thead>
            <tbody>
              {data.sido.map((s) => (
                <tr
                  key={s.sido}
                  onClick={() => {
                    setSido(s.sido)
                    setLimit(PAGE)
                    document.getElementById('tr-regions')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
                  }}
                >
                  <td className="name">{s.sido}</td>
                  <td className="num strong">
                    <Delta v={s.chg3} />
                  </td>
                  <td className="bar">
                    <DivBar v={s.chg3} max={sidoMax} />
                  </td>
                  <td className="num">
                    <Delta v={s.lastChg} />
                  </td>
                  <td className="num">{s.upShare != null ? `${s.upShare.toFixed(0)}%` : '—'}</td>
                  <td className="num">
                    <Delta v={s.volChg} digits={1} />
                  </td>
                  <td className="num">{s.strong ? `${s.strong}곳` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="scr-section">
        <div className="scr-head">
          <h2>다음 달 상승 신호 상위 10곳</h2>
          <span className="perf-since">
            {monthLabel(data.signalMonth)}까지 자료 → {monthLabel(data.targetMonth)} 전망
          </span>
        </div>
        <p className="scr-note">
          최근 두 달 스스로 오른 정도와 반경 25km 주변 지역이 오른 정도를 함께 봅니다. 부동산 가격은 오르던 곳이
          조금 더 오르고, 주변으로 번지는 경향이 있습니다. 점수는 전국 시군구 사이의 상대 순위(0~100)이며, 오른다는
          보장이 아닙니다.
        </p>
        <ol className="tr-top">
          {top.map((r) => (
            <li key={r.code}>
              <button type="button" onClick={() => locate(r)} title="지도에서 보기">
                <span className="tr-rank">{r.rank}</span>
                <span className="tr-name">
                  <b>{r.name}</b>
                  <small>{r.sido}</small>
                </span>
                <span className="tr-score">
                  <i style={{ width: `${r.score ?? 0}%` }} aria-hidden />
                  <em>{r.score?.toFixed(0)}</em>
                </span>
                <span className="tr-sub">
                  자체 <Delta v={r.own} /> · 주변 <Delta v={r.nbr} />
                </span>
              </button>
            </li>
          ))}
        </ol>
      </section>

      <section className="scr-section">
        <div className="scr-head">
          <h2>예측 검증 기록</h2>
          <span className="perf-since">매달 점수를 기록해 두고 다음 달 실제 결과로 채점</span>
        </div>
        {bt.tests > 0 && (
          <p className="scr-note">
            {bt.finalOnly ? '확정된' : '잠정치를 포함한'} {bt.tests}번의 검증에서 상승 신호 상위 20% 지역은 다음 달{' '}
            <b>{bt.topUp?.toFixed(0)}%</b>가 실제로 올랐습니다. 전체 평균 {bt.allUp?.toFixed(0)}%, 하위 20%{' '}
            {bt.botUp?.toFixed(0)}%와 비교됩니다.
            {bt.tests < 6 && ' 아직 검증 횟수가 적어 우연일 수 있습니다. 기록이 쌓일수록 믿을 만해집니다.'}
          </p>
        )}
        <div className="scr-tblwrap">
          <table className="perf-kinds">
            <thead>
              <tr>
                <th>신호 → 결과</th>
                <th className="num">채점 지역</th>
                <th className="num">상위 20% 상승 비율</th>
                <th className="num">전체</th>
                <th className="num">하위 20%</th>
                <th className="num">상위 20% 중위 변동</th>
                <th className="num">순위 상관</th>
                <th>당시 상위 지역</th>
              </tr>
            </thead>
            <tbody>
              {[...data.track].reverse().map((t) => (
                <tr key={t.signalYm} className="nohover">
                  <td className="name">
                    {monthLabel(t.signalYm)} → {monthLabel(t.targetYm)}
                    {t.pending ? <small> 결과 대기</small> : t.provisional ? <small> 잠정</small> : null}
                  </td>
                  <td className="num">{t.n ?? '—'}</td>
                  <td className="num strong">{t.topUp != null ? `${t.topUp.toFixed(0)}%` : '—'}</td>
                  <td className="num">{t.allUp != null ? `${t.allUp.toFixed(0)}%` : '—'}</td>
                  <td className="num">{t.botUp != null ? `${t.botUp.toFixed(0)}%` : '—'}</td>
                  <td className="num">
                    <Delta v={t.topMedian} />
                  </td>
                  <td className="num">{t.ic != null ? t.ic.toFixed(2) : '—'}</td>
                  <td className="tr-names">{t.top.slice(0, 3).join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="scr-section" id="tr-regions">
        <div className="scr-head">
          <h2>시군구별 동향·신호</h2>
          <select
            className="list-sort"
            value={sido}
            aria-label="시도"
            onChange={(e) => {
              setSido(e.target.value)
              setLimit(PAGE)
            }}
          >
            <option value="all">전국</option>
            {sidos.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            className="list-sort"
            value={sort}
            aria-label="정렬"
            onChange={(e) => {
              setSort(e.target.value as SortId)
              setLimit(PAGE)
            }}
          >
            {SORTS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
          <input
            className="tr-q"
            type="search"
            value={query}
            placeholder="시군구 검색"
            aria-label="시군구 검색"
            onChange={(e) => {
              setQuery(e.target.value)
              setLimit(PAGE)
            }}
          />
          <span className="perf-count">{rows.length}곳</span>
        </div>
        <ul className="perf-list tr-list">
          {rows.slice(0, limit).map((r) => (
            <li key={r.code} className={open === r.code ? 'open' : undefined}>
              <button
                type="button"
                className="tr-row"
                aria-expanded={open === r.code}
                onClick={() => setOpen(open === r.code ? null : r.code)}
              >
                <span className="tr-name">
                  <b>{r.name}</b>
                  <small>{r.sido}</small>
                </span>
                <TierBadge t={r.tier} />
                <span className="tr-cell">
                  <small>3개월</small>
                  <Delta v={r.chg3} />
                </span>
                <span className="tr-cell bar">
                  <DivBar v={r.chg3} max={chgMax} />
                </span>
                <span className="tr-cell">
                  <small>점수</small>
                  {r.score != null ? r.score.toFixed(0) : '—'}
                </span>
                <span className="tr-cell">
                  <small>거래량</small>
                  <Delta v={r.volChg} digits={0} />
                </span>
              </button>
              {open === r.code && (
                <>
                  <RegionDetail r={r} prov={prov} />
                  <button type="button" className="list-more tr-go" onClick={() => locate(r)}>
                    지도에서 {r.name} 아파트 보기 →
                  </button>
                </>
              )}
            </li>
          ))}
        </ul>
        {rows.length > limit && (
          <button type="button" className="list-more" onClick={() => setLimit(limit + PAGE)}>
            더 보기 ({limit} / {rows.length})
          </button>
        )}
      </section>

      <section className="scr-section">
        <div className="scr-caveat">
        <b>계산 방법과 한계</b>
        <ul>
          <li>가격 변동: {data.method.price}. {data.method.aggregate}.</li>
          <li>
            상승 신호: {data.method.score}. 신호 달에 비교 칸이 {data.method.minCells}개 미만인 시군구는 '표본 부족'으로
            점수를 매기지 않습니다.
          </li>
          <li>
            거래량 증가, '주변보다 싼 지역이 따라 오른다'는 신호도 검증했지만 과거 자료에서 오히려 반대로 움직여 넣지
            않았습니다.
          </li>
          <li>
            자료는 {ymLabel(data.months[0])}부터 쌓였습니다. 검증 횟수가 적어 우연일 가능성이 남아 있으며, 금리·정책·공급
            같은 외부 요인은 반영하지 않습니다.
          </li>
          <li>상가·토지는 같은 물건의 반복 거래가 드물어 가격 지수 대신 거래량만 집계합니다.</li>
          <li>교육·참고용 통계이며 투자 권유가 아닙니다. 판단과 책임은 본인에게 있습니다.</li>
        </ul>
        </div>
      </section>
    </div>
  )
}
