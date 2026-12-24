import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fetchPerformance } from '../lib/api'
import type { PerformanceFile, PerformancePick, PickOutcome, PropertyType } from '../types'

// 판정 상태 색 — 상태 팔레트(좋음/주의/심각/위험) + 중립 회색. 색만으로 뜻을 전하지 않도록
// 목록에서는 항상 글자 배지와 함께 쓴다.
const STATUS_COLOR: Record<PickOutcome, string> = {
  confirmed: '#0aac23',
  weak: '#fbb315',
  cancelled: '#f18a59',
  refuted: '#dc3c3d',
  pending: '#c2c2c2',
  closed: '#2563eb',
  withdrawn: '#f18a59',
  open: '#c2c2c2',
}

const URGENT_SERIES: { key: PickOutcome; label: string }[] = [
  { key: 'confirmed', label: '할인 확인' },
  { key: 'weak', label: '약한 확인' },
  { key: 'refuted', label: '시세 하락' },
  { key: 'cancelled', label: '계약 해제' },
  { key: 'pending', label: '검증 대기' },
]

const AUCTION_SERIES: { key: PickOutcome; label: string }[] = [
  { key: 'closed', label: '낙찰 추정' },
  { key: 'withdrawn', label: '취소·철회 추정' },
  { key: 'open', label: '진행 중' },
]

const KINDS = [
  { id: 'all', label: '전체' },
  { id: 'apt', label: '아파트' },
  { id: 'commercial', label: '상가' },
  { id: 'land', label: '토지' },
  { id: 'auction', label: '공매' },
] as const

const PAGE = 40

function eok(man: number | undefined | null): string {
  if (man == null) return '—'
  return man >= 10000 ? `${(man / 10000).toFixed(2)}억` : `${Math.round(man).toLocaleString()}만`
}

function pct(v: number | null | undefined, digits = 0): string {
  return v == null ? '—' : `${v.toFixed(digits)}%`
}

function mmdd(iso?: string | null): string {
  return iso ? `${iso.slice(5, 7)}.${iso.slice(8, 10)}` : ''
}

/** 급매 값 표기 — 아파트는 거래가, 상가·토지는 ㎡당 단가(만원) */
function urgentValue(p: PerformancePick, v: number | undefined): string {
  if (v == null) return '—'
  if (p.kind === 'apt') return eok(v)
  return `㎡당 ${v >= 100 ? Math.round(v).toLocaleString() : v.toFixed(1)}만`
}

function detail(p: PerformancePick): string {
  if (p.kind === 'auction') {
    const parts = [`추천 때 최저가 ${eok(p.pickBid)}${p.pickRate != null ? `(감정가의 ${Math.round(p.pickRate)}%)` : ''}`]
    if (p.lastBid != null && p.lastBid !== p.pickBid)
      parts.push(`이후 ${eok(p.lastBid)}${p.lastRate != null ? `(${Math.round(p.lastRate)}%)` : ''}`)
    if (p.extraFails) parts.push(`추가 유찰 ${p.extraFails}회`)
    if (p.status === 'open')
      parts.push([p.lastStatus ? `현재 ${p.lastStatus}` : '', p.closeAt ? `마감 ${p.closeAt}` : ''].filter(Boolean).join(' · ') || '진행 중')
    else parts.push(`마감 ${p.closeAt || '미상'} · ${mmdd(p.goneAt)} 목록에서 빠짐${p.days != null ? ` (추천 후 ${p.days}일)` : ''}`)
    return parts.join(' · ')
  }
  const head = `추천가 ${urgentValue(p, p.pickValue)} · 당시 시세 ${urgentValue(p, p.refValue)}`
  if (p.status === 'cancelled') return `${head} → 추천 거래가 계약 해제됨`
  if (!p.followN) return `${head} → 새 거래 아직 없음`
  const tail = `새 거래 ${p.followN}건 중위 ${urgentValue(p, p.followMedian)}`
  if (p.status === 'pending') return `${head} → ${tail} (2건부터 판정)`
  return `${head} → ${tail} · 격차 ${p.retention}% 유지`
}

function StatusBadge({ s, label }: { s: PickOutcome; label: string }) {
  return (
    <span className={`perf-badge st-${s}`}>
      <i style={{ background: STATUS_COLOR[s] }} aria-hidden />
      {label}
    </span>
  )
}

function MonthlyChart({
  title,
  data,
  series,
}: {
  title: string
  data: Record<string, number | string>[]
  series: { key: PickOutcome; label: string }[]
}) {
  const last = series[series.length - 1].key
  return (
    <figure className="perf-chart">
      <figcaption>{title}</figcaption>
      <ResponsiveContainer width="100%" height={210}>
        <BarChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -18 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="#e7e7e7" />
          <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: '#c2c2c2' }} tick={{ fontSize: 12, fill: '#5b6370' }} />
          <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: '#5b6370' }} />
          <Tooltip
            cursor={{ fill: 'rgba(37,99,235,.06)' }}
            contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e5e7eb' }}
            formatter={(v: number, name: string) => [`${v}건`, name]}
          />
          <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
          {series.map((s) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              name={s.label}
              stackId="a"
              fill={STATUS_COLOR[s.key]}
              stroke="#fff"
              strokeWidth={1}
              radius={s.key === last ? [4, 4, 0, 0] : 0}
              maxBarSize={44}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </figure>
  )
}

export default function PerformancePanel({
  onLocate,
}: {
  onLocate: (lat: number, lng: number, tab: PropertyType, label?: string) => void
}) {
  const [data, setData] = useState<PerformanceFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState<string>('all')
  const [status, setStatus] = useState<string>('all')
  const [coachOnly, setCoachOnly] = useState(false)
  const [limit, setLimit] = useState(PAGE)

  useEffect(() => {
    fetchPerformance()
      .then(setData)
      .catch(() => setError('추천 실적 자료가 아직 없습니다. 다음 자동 수집 뒤에 생성됩니다.'))
  }, [])

  const monthly = useMemo(
    () => (data?.monthly ?? []).map((m) => ({ ...m, label: `${Number(m.ym.slice(5, 7))}월` })),
    [data],
  )

  const picks = useMemo(() => {
    if (!data) return []
    return data.picks.filter(
      (p) =>
        (kind === 'all' || p.kind === kind) &&
        (status === 'all' || p.status === status) &&
        (!coachOnly || p.coach),
    )
  }, [data, kind, status, coachOnly])

  if (error) return <div className="screener"><p className="scr-loading">{error}</p></div>
  if (!data) return <div className="screener"><p className="scr-loading">추천 실적 불러오는 중…</p></div>

  const u = data.urgent
  const a = data.auction
  const statusOptions = kind === 'auction' ? AUCTION_SERIES : kind === 'all' ? [...URGENT_SERIES, ...AUCTION_SERIES] : URGENT_SERIES

  return (
    <div className="screener perf">
      <section className="scr-section">
        <div className="scr-head">
          <h2>오늘의 추천 실적</h2>
          <span className="perf-since">
            {data.since} 부터 · {data.generatedAt} 기준
          </span>
        </div>
        <p className="scr-note">
          매일 뽑은 오늘의 추천을 그 뒤에도 계속 지켜보며 결과를 쌓습니다. 급매는 추천 이후 새로 신고된
          실거래로 '정말 싼 가격이었나'를, 공매는 같은 물건관리번호를 매일 추적해 유찰·종결 여부를 확인합니다.
        </p>
        <div className="scr-stats perf-stats">
          <div>
            <b>{data.total.toLocaleString()}건</b>
            <span>누적 추천 (코칭 1픽 {data.coachN}건)</span>
          </div>
          <div>
            <b>{pct(u.confirmRate)}</b>
            <span>
              급매 할인 확인률 · 판정 {u.judged}건 중 {u.confirmed}건
            </span>
          </div>
          <div>
            <b>{pct(data.coach.confirmRate)}</b>
            <span>코칭 1픽(급매) 할인 확인률 · 판정 {data.coach.judged}건</span>
          </div>
          <div>
            <b>
              {a.closed} / {a.withdrawn} / {a.open}
            </b>
            <span>공매 낙찰 추정 / 취소 추정 / 진행 중</span>
          </div>
          <div>
            <b>{a.avgExtraFails != null ? `${a.avgExtraFails.toFixed(1)}회` : '—'}</b>
            <span>
              공매 추천 뒤 추가 유찰 평균
              {a.medianDaysToClose != null && ` · 종결까지 중위 ${a.medianDaysToClose}일`}
            </span>
          </div>
        </div>
      </section>

      <section className="scr-section">
        <div className="scr-head">
          <h2>유형별 급매 판정</h2>
        </div>
        <div className="scr-tblwrap">
          <table className="perf-kinds">
            <thead>
              <tr>
                <th>유형</th>
                <th className="num">추천</th>
                <th className="num">판정</th>
                <th className="num">할인 확인률</th>
                <th className="num">시세 하락 아님</th>
                <th className="num">격차 유지율(중위)</th>
                <th className="num">계약 해제</th>
                <th className="num">검증 대기</th>
              </tr>
            </thead>
            <tbody>
              {(['apt', 'commercial', 'land'] as const).map((k) => {
                const s = u.byKind[k]
                return (
                  <tr key={k} onClick={() => setKind(k)}>
                    <td className="name">{k === 'apt' ? '아파트' : k === 'commercial' ? '상가' : '토지'}</td>
                    <td className="num">{s.n}</td>
                    <td className="num">{s.judged}</td>
                    <td className="num strong">{pct(s.confirmRate)}</td>
                    <td className="num">{pct(s.holdRate)}</td>
                    <td className="num">{s.medianRetention != null ? `${s.medianRetention}%` : '—'}</td>
                    <td className="num">{s.cancelled}</td>
                    <td className="num">{s.pending}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="scr-section perf-charts">
        <MonthlyChart title="월별 급매 추천 판정 (추천한 달 기준)" data={monthly} series={URGENT_SERIES} />
        <MonthlyChart title="월별 공매 추천 결과 (추천한 달 기준)" data={monthly} series={AUCTION_SERIES} />
      </section>

      <section className="scr-section">
        <div className="scr-head">
          <h2>추천 이력</h2>
          <div className="scr-kinds">
            {KINDS.map((k) => (
              <button
                key={k.id}
                type="button"
                className={kind === k.id ? 'on' : undefined}
                onClick={() => {
                  setKind(k.id)
                  setStatus('all')
                  setLimit(PAGE)
                }}
              >
                {k.label}
              </button>
            ))}
          </div>
          <select
            className="list-sort"
            value={status}
            aria-label="판정 상태"
            onChange={(e) => {
              setStatus(e.target.value)
              setLimit(PAGE)
            }}
          >
            <option value="all">모든 판정</option>
            {statusOptions.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </select>
          <label className="perf-coach">
            <input type="checkbox" checked={coachOnly} onChange={(e) => setCoachOnly(e.target.checked)} /> 코칭 1픽만
          </label>
          <span className="perf-count">{picks.length.toLocaleString()}건</span>
        </div>
        <ul className="perf-list">
          {picks.slice(0, limit).map((p) => (
            <li key={p.id}>
              <button
                type="button"
                className="perf-row"
                title="지도에서 보기"
                onClick={() => onLocate(p.lat, p.lng, p.kind as PropertyType, p.title)}
              >
                <span className="perf-date">{mmdd(p.date)}</span>
                <span className="perf-main">
                  <span className="perf-title">
                    <span className={`pick-kind k-${p.kind}`}>{p.kindLabel}</span>
                    {p.coach && <span className="perf-coachtag">1픽</span>}
                    <b>{p.title}</b>
                  </span>
                  <span className="perf-sub">{p.sub}</span>
                  <span className="perf-detail">{detail(p)}</span>
                </span>
                <StatusBadge s={p.status} label={p.statusLabel} />
              </button>
            </li>
          ))}
        </ul>
        {picks.length > limit && (
          <button type="button" className="list-more" onClick={() => setLimit((n) => n + PAGE)}>
            더 보기 ({limit} / {picks.length})
          </button>
        )}
      </section>

      <section className="scr-section">
        <div className="scr-caveat">
          <b>판정 기준</b>
          <ul>
            <li>
              급매는 추천 당시 데이터에 없던 <b>새 실거래</b>만 검증에 씁니다(아파트: 같은 단지·같은 전용면적,
              상가·토지: 같은 물건의 ㎡당 단가). 격차 유지율 = (새 거래 중위값 − 추천가) ÷ (당시 시세 − 추천가).
              새 거래 {data.method.minFollow}건 이상에서 유지율 {data.method.confirmRetention}% 이상이면 '할인 확인',
              0~{data.method.confirmRetention}% '약한 확인', 0 미만 '시세 하락'입니다. 추천 후{' '}
              {data.method.urgentTrackDays}일까지 지켜봅니다.
            </li>
            <li>
              '계약 해제'는 추천한 거래가 국토부 자료에서 해제 신고되어 사라진 경우입니다 — 그 가격 신호 자체가 무효였다는 뜻입니다.
            </li>
            <li>
              공매는 입찰 마감 뒤 온비드 목록에서 빠지면 '낙찰 추정', 마감 전에 빠지면 '취소·철회 추정'으로 봅니다.
              지금 쓰는 목록 자료에는 낙찰가가 없어 <b>추정</b>이며, 유찰 뒤 다음 회차 공고가 늦게 올라오는 경우도 일부 섞일 수
              있습니다. 다시 공고되면 '진행 중'으로 되돌립니다.
            </li>
            <li>
              '할인 확인'은 그 가격이 시세보다 낮았다는 뜻이지, 같은 가격에 살 수 있었다거나 수익이 났다는 뜻은 아닙니다.
              투자 권유가 아니며 판단과 책임은 본인에게 있습니다.
            </li>
          </ul>
        </div>
      </section>
    </div>
  )
}
