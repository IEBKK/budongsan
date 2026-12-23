import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { fetchSearchIndex } from '../lib/api'
import type { SearchItem } from '../types'

interface Props {
  onPick: (item: SearchItem) => void
  /** 첫화면 중앙의 큰 검색창 모드 */
  hero?: boolean
}

export default function SearchBox({ onPick, hero }: Props) {
  const [query, setQuery] = useState('')
  // 시도별 파일을 목록 순서 그대로 둔다 — 도착 순서와 무관하게 결과 순서가 일정하도록.
  const [chunks, setChunks] = useState<SearchItem[][] | null>(null)
  const [loading, setLoading] = useState(false)
  const requested = useRef(false)
  const items = useMemo(() => (chunks ? chunks.flat() : null), [chunks])
  const [open, setOpen] = useState(false)
  // 키보드(↑↓)로 고른 결과 위치. -1 = 아직 고르지 않음 (Enter 는 첫 결과)
  const [active, setActive] = useState(-1)
  const boxRef = useRef<HTMLDivElement>(null)
  const listRef = useRef<HTMLUListElement>(null)

  // 검색 인덱스(시도별 파일)는 첫 입력 시점에 한 번만 받아온다 (3.3).
  // 도착한 시도부터 바로 검색되도록 파일마다 이어 붙인다.
  useEffect(() => {
    if (!query || requested.current) return
    requested.current = true
    setChunks([])
    setLoading(true)
    fetchSearchIndex((idx, chunk) =>
      setChunks((prev) => {
        const next = prev ? prev.slice() : []
        next[idx] = chunk
        return next
      }),
    )
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [query])

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const q = query.trim()
  // 띄어쓰기 무시: '반포 자이' 와 '반포자이' 를 같게 본다. 단어 여러 개는 모두 포함해야 한다.
  const results = useMemo(() => {
    if (!q || !items) return []
    const words = q.split(/\s+/).filter(Boolean)
    const joined = q.replace(/\s+/g, '')
    const hit = (it: SearchItem) => {
      const text = `${it.n} ${it.a}`
      const compact = text.replace(/\s+/g, '')
      return compact.includes(joined) || words.every((w) => text.includes(w))
    }
    // 단지명이 검색어로 시작하는 것을 먼저
    const out = items.filter(hit)
    out.sort((a, b) => Number(b.n.startsWith(words[0])) - Number(a.n.startsWith(words[0])))
    return out.slice(0, 12)
  }, [q, items])

  useEffect(() => setActive(-1), [q])
  useEffect(() => {
    if (active < 0) return
    listRef.current?.querySelectorAll('button')[active]?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const pick = (it: SearchItem) => {
    onPick(it)
    setOpen(false)
    setQuery('')
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      if (open && q) {
        e.preventDefault()
        setOpen(false)
      } else if (query) {
        setQuery('')
      }
      return
    }
    if (!results.length) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setOpen(true)
      setActive((i) => (i + 1) % results.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => (i <= 0 ? results.length - 1 : i - 1))
    } else if (e.key === 'Enter' && open) {
      e.preventDefault()
      pick(results[Math.max(active, 0)])
    }
  }

  return (
    <div className={hero ? 'search hero' : 'search'} ref={boxRef}>
      <input
        type="search"
        value={query}
        // 모바일에서는 자동 포커스가 키보드를 바로 띄워 첫인상을 해친다 — 포인터 환경에서만.
        autoFocus={hero && window.matchMedia('(hover: hover)').matches}
        placeholder={hero ? '단지명이나 지역으로 검색 — 예: 반포자이, 수원시' : '단지명 · 지역 검색'}
        aria-label="단지명 또는 지역 검색"
        role="combobox"
        aria-expanded={open && Boolean(q)}
        aria-controls="search-results"
        aria-autocomplete="list"
        aria-activedescendant={active >= 0 && results[active] ? `sr-${results[active].i}` : undefined}
        onKeyDown={onKeyDown}
        onChange={(e) => {
          setQuery(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
      />
      {open && q && (
        <ul className="search-results" id="search-results" role="listbox" ref={listRef}>
          {loading && !results.length && <li className="search-empty">인덱스 불러오는 중…</li>}
          {!loading && items && !results.length && (
            <li className="search-empty">
              검색 결과가 없습니다. 아파트 단지명이나 시·구·동 이름으로 찾아보세요.
            </li>
          )}
          {results.map((it, i) => (
            <li key={it.i} id={`sr-${it.i}`} role="option" aria-selected={i === active}>
              <button
                type="button"
                tabIndex={-1}
                className={i === active ? 'active' : undefined}
                onMouseEnter={() => setActive(i)}
                onClick={() => pick(it)}
              >
                <b>{it.n}</b>
                <span>{it.a}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
