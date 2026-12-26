import type {
  AuctionIndex,
  AuctionShard,
  Meta,
  PerformanceFile,
  RegionSummary,
  ScreenerFile,
  SearchItem,
  SearchManifest,
  SearchShard,
  TradeFile,
  TradeType,
  TrendFile,
} from '../types'

const BASE = `${import.meta.env.BASE_URL}data/`.replace(/\/{2,}/g, '/')

const cache = new Map<string, Promise<unknown>>()

function load<T>(path: string): Promise<T> {
  let hit = cache.get(path)
  if (!hit) {
    hit = fetch(BASE + path).then((res) => {
      if (!res.ok) throw new Error(`${path} 로딩 실패 (${res.status})`)
      return res.json()
    })
    // 실패는 캐시에 남기지 않는다 — 다음 pan 에서 재시도할 수 있어야 한다.
    hit.catch(() => cache.delete(path))
    cache.set(path, hit)
  }
  return hit as Promise<T>
}

export const fetchMeta = () => load<Meta>('meta.json')

/**
 * 검색 인덱스는 시도별 파일로 나뉘어 있다. 목록을 받은 뒤 전부 병렬로 받고,
 * 파일이 도착하는 대로 onShard(목록 순번, 항목) 로 넘겨 먼저 온 지역부터 결과를 보여 준다.
 * 일부 파일이 실패해도 나머지로 검색되게 하고, 전부 실패했을 때만 reject 한다.
 */
export async function fetchSearchIndex(
  onShard: (index: number, items: SearchItem[]) => void,
): Promise<void> {
  const manifest = await load<SearchManifest>('search/index.json')
  const results = await Promise.allSettled(
    manifest.shards.map((s, idx) =>
      load<SearchShard>(`search/${s.k}.json`).then((shard) => {
        const items: SearchItem[] = []
        for (const g of shard.regions) {
          for (const [i, n, umd, y, x] of g.items) {
            items.push({ i, n, a: `${g.r} ${umd}`, c: g.c, y, x })
          }
        }
        onShard(idx, items)
      }),
    ),
  )
  if (results.length && results.every((r) => r.status === 'rejected')) {
    throw new Error('검색 인덱스 로딩 실패')
  }
}
/** 공매는 시도별 파일로 나뉘어 있다. 목록(경계상자 포함)을 먼저 받고 필요한 시도만 받는다. */
export const fetchAuctionIndex = () => load<AuctionIndex>('auction/index.json')
export const fetchAuctionShard = (sido: string) => load<AuctionShard>(`auction/${sido}.json`)
export const fetchScreener = () => load<ScreenerFile>('screener.json')

/** 유형별 전국 시군구 요약 (줌아웃 시 집계 마커용) */
export const fetchNationSummary = (kind: TradeType) =>
  load<{ regions: RegionSummary[] }>(`summary/${kind}.json`)

const loaded = new Map<string, TradeFile>()

function key(kind: TradeType, code: string) {
  return `${kind}/${code}`
}

export async function ensureRegion(kind: TradeType, code: string): Promise<TradeFile> {
  const file = await load<TradeFile>(`${kind}/${code}.json`)
  loaded.set(key(kind, code), file)
  return file
}

/** 이미 받아둔 지역 파일만 동기적으로 꺼낸다 */
export function peekRegion(kind: TradeType, code: string): TradeFile | undefined {
  return loaded.get(key(kind, code))
}

export const fetchPerformance = () => load<PerformanceFile>('performance.json')
export const fetchTrend = () => load<TrendFile>('trend.json')
