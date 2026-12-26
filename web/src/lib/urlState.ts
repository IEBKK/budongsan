import type { TabId } from '../types'

/**
 * 화면 상태 ↔ 주소 해시.
 *
 *   (빈 해시)                         첫화면
 *   #/apt                             아파트 탭, 전국 시점
 *   #/apt/37.50120,127.03960,15       아파트 탭, 그 위치·줌
 *   #/apt/37.50120,127.03960,15/a1b2  …그리고 a1b2 물건 상세가 열린 상태
 *
 * GitHub Pages 는 경로 라우팅이 안 되므로 해시를 쓴다. 새로고침·링크 공유·브라우저 뒤로가기가
 * 이 형식 하나로 해결된다.
 */
export interface UrlState {
  /** null = 첫화면 */
  tab: TabId | null
  lat?: number
  lng?: number
  zoom?: number
  sel?: string
}

const TAB_IDS: readonly TabId[] = ['apt', 'commercial', 'land', 'auction', 'screener', 'coach', 'performance', 'trend']

// 한반도 남부 + 제주를 넉넉히 감싸는 범위. 밖이면 잘못된 링크로 보고 위치를 버린다.
const LAT_RANGE = [32, 39.5] as const
const LNG_RANGE = [124, 132.5] as const
const ZOOM_RANGE = [5, 19] as const

const within = (v: number, [lo, hi]: readonly [number, number]) => Number.isFinite(v) && v >= lo && v <= hi

export function parseHash(hash: string): UrlState {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean)
  const tab = TAB_IDS.find((t) => t === parts[0]) ?? null
  if (!tab) return { tab: null }
  const out: UrlState = { tab }
  const [lat, lng, zoom] = (parts[1] ?? '').split(',').map(Number)
  if (within(lat, LAT_RANGE) && within(lng, LNG_RANGE) && within(zoom, ZOOM_RANGE)) {
    out.lat = lat
    out.lng = lng
    out.zoom = Math.round(zoom)
  }
  // 물건 id 는 파이프라인이 만드는 짧은 16진수 해시다.
  if (parts[2] && /^[0-9a-z_-]{1,40}$/i.test(parts[2])) out.sel = parts[2]
  return out
}

export function buildHash(s: UrlState): string {
  if (!s.tab) return ''
  let h = `#/${s.tab}`
  const map = s.tab !== 'screener' && s.tab !== 'coach' && s.tab !== 'performance' && s.tab !== 'trend'
  if (map && s.lat !== undefined && s.lng !== undefined && s.zoom !== undefined) {
    h += `/${s.lat.toFixed(5)},${s.lng.toFixed(5)},${s.zoom}`
    if (s.sel) h += `/${s.sel}`
  }
  return h
}
