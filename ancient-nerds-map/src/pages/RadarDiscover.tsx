import { lazy, memo, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import PageStatsBar from '../components/layout/PageStatsBar'
import RadarGuestCard from './RadarGuestCard'
import { config } from '../config'
import { globeUrlForSite } from '../constants/brand'
import { shareOrCopy } from '../utils/share'
import {
  canPlot, defaultFilters, eventKey, eventTime, filterIndex, prepareSearch, publicRows,
  readFilters, readSeen, saveLocal, FILTER_KEY, SEEN_KEY,
  type RadarSummary, type RadarFilters,
} from './radarIndex'

const RadarMap = lazy(() => import('../components/RadarMap'))
const API = config.api.baseUrl + '/radar/'
const dateFormat = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const formatDate = (date: string | null) => date && Number.isFinite(Date.parse(date)) ? dateFormat.format(new Date(date)) : 'Date unknown'
const kindLabel = (row: RadarSummary) => row.event_kind === 'new_place' ? 'New place' : 'New evidence'
const statusLabel = (row: RadarSummary) => row.enrichment_status === 'promoted' ? 'On globe' : 'Under review'
const sourceLabel = (row: RadarSummary) => row.source_count === 1 ? '1 video' : row.source_count + ' videos'
const locationLabel = (row: RadarSummary) => row.location_conflict ? 'Location disputed' : !canPlot(row) ? 'No coordinates' : ''

export interface Evidence {
  event_id: string
  video_id: string
  verified: boolean
  channel_name: string | null
  timestamp_seconds: number | null
  published_at: string | null
  facts: string[]
  deep_url: string
}

interface Detail {
  id: string
  source?: string
  enrichment_status: string
  description: string | null
  facts: string[]
  confidence: string | null
  evidence: Evidence[]
  wikipedia_url: string | null
  thumbnail_url: string | null
  screenshot_url: string | null
}

async function readPublic<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(API + path, { signal, credentials: 'omit', cache: 'no-store' })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  return response.json()
}

function useIndex() {
  const [data, setData] = useState<{ items: RadarSummary[]; revision: string } | null>(null)
  const [checked, setChecked] = useState<Date | null>(null)
  const [error, setError] = useState(false)
  const request = useRef<AbortController | null>(null)
  const revision = useRef<string | null>(null)
  const refresh = useCallback(async (force = false) => {
    request.current?.abort()
    const { signal } = request.current = new AbortController()
    try {
      if (!force && revision.current !== null) {
        const version = await readPublic<{ revision: string }>('revision', signal)
        if (signal.aborted) return
        if (version.revision === revision.current) {
          setError(false)
          setChecked(new Date())
          return
        }
      }
      const result = await readPublic<{ items: RadarSummary[]; revision: string }>('index', signal)
      if (signal.aborted) return
      const items = publicRows(result.items)
      revision.current = result.revision
      setData({ items, revision: result.revision })
      setChecked(new Date())
      setError(false)
      saveLocal(SEEN_KEY, items.map(eventKey))
    } catch {
      if (!signal.aborted) setError(true)
    }
  }, [])

  useEffect(() => {
    const resume = () => { if (!document.hidden) void refresh() }
    const offline = () => setError(true)
    void refresh()
    const timer = window.setInterval(resume, 120000)
    document.addEventListener('visibilitychange', resume)
    window.addEventListener('online', resume)
    window.addEventListener('offline', offline)
    return () => {
      request.current?.abort()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', resume)
      window.removeEventListener('online', resume)
      window.removeEventListener('offline', offline)
    }
  }, [refresh])

  return { data, checked, error, refresh }
}

function evidenceTime(seconds: number | null) {
  return seconds == null ? 'No timestamp' : Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
}

function readCitation() {
  return new URLSearchParams(location.hash.slice(1)).get('evidence')
}

export function RadarSources({ item, siteId }: { item: Pick<Detail, 'evidence' | 'facts'>; siteId?: string | null }) {
  const [citation, setCitation] = useState(readCitation)
  const current = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!siteId) return
    const change = () => setCitation(readCitation())
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [siteId])
  useLayoutEffect(() => {
    current.current?.scrollIntoView?.({ block: 'nearest' })
  }, [citation, item])
  const verified = item.evidence.filter(ref => ref.verified && ref.timestamp_seconds != null)
  const unverified = item.evidence.filter(ref => !ref.verified || ref.timestamp_seconds == null)
  const linked = new Set(item.evidence.flatMap(ref => ref.facts))
  const unlinked = item.facts?.filter(fact => !linked.has(fact)) ?? []
  function reference(ref: Evidence) {
    const link = siteId && ref.verified && ref.timestamp_seconds != null && ref.event_id
      ? '#item=' + encodeURIComponent(siteId) + '&evidence=' + encodeURIComponent(ref.event_id) : null
    const selected = !!link && citation === ref.event_id
    return (
      <article key={ref.event_id || ref.video_id + '-' + ref.timestamp_seconds} className="rd-reference"
        ref={selected ? current : undefined} aria-current={selected || undefined}>
        <a href={ref.deep_url} target="_blank" rel="noopener noreferrer">
          {ref.channel_name || 'YouTube'} · {evidenceTime(ref.timestamp_seconds)} ↗
        </a>
        <small>{formatDate(ref.published_at)}</small>
        {link && <a className="rd-citation-link" href={link}>Link to this citation</a>}
        {ref.facts.map(fact => <p key={fact}>{fact}</p>)}
      </article>
    )
  }
  return (
    <>
      {verified.length > 0 && <section><h3>Verified evidence</h3>{verified.map(reference)}</section>}
      {(unverified.length > 0 || unlinked.length > 0) && (
        <section className="rd-unverified"><h3>Unverified leads</h3>{unverified.map(reference)}
          {unlinked.map((fact, i) => <p key={i}>{fact}</p>)}
        </section>
      )}
      {!item.evidence.length && !unlinked.length && <p>No video references available yet.</p>}
    </>
  )
}

function Details({ row, onClose }: { row: RadarSummary; onClose: () => void }) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [failure, setFailure] = useState(false)
  const [attempt, retry] = useState(0)
  const [share, setShare] = useState('')
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    closeRef.current?.focus({ preventScroll: true })
    const controller = new AbortController()
    const { signal } = controller
    setFailure(false)
    readPublic<Detail>('item/' + encodeURIComponent(row.id), signal)
      .then(item => {
        if (signal.aborted) return
        if (item.id !== row.id || item.source === 'user' ||
            !['promoted', 'enriched'].includes(item.enrichment_status) || !Array.isArray(item.evidence)) {
          throw new Error('Not a public item')
        }
        setDetail(item)
      })
      .catch(() => { if (!signal.aborted) setFailure(true) })
    return () => controller.abort()
  }, [row.id, attempt])

  return (
    <aside className="rd-detail" role="dialog" aria-labelledby="rd-title"
      onKeyDown={e => { if (e.key === 'Escape') onClose() }}>
      <div className="rd-detail-tools">
        <button onClick={async () => {
          try {
            const result = await shareOrCopy(row.display_name, location.href)
            setShare(result === 'copied' ? 'Link copied' : '')
          } catch { setShare('Copy the link from the address bar') }
        }}>{share || 'Share ↗'}</button>
        <button ref={closeRef} aria-label="Close details" onClick={onClose}>Close ×</button>
      </div>
      <div className="rd-detail-body">
        <div className={row.event_kind === 'new_place' ? 'rd-place' : 'rd-evidence'}>
          {kindLabel(row)} · {statusLabel(row)} · {sourceLabel(row)}
        </div>
        <h2 id="rd-title">{row.display_name}</h2>
        <p>{[row.country, row.site_type, row.period_name].filter(Boolean).join(' · ')}</p>
        <small>{row.event_kind === 'new_place' ? 'First recorded' : 'Evidence added'} · {formatDate(eventTime(row))}</small>
        {row.is_speculative && <p className="rd-warning">Speculative report</p>}
        {locationLabel(row) && <p className="rd-warning">{locationLabel(row)} · Position withheld</p>}
        {detail && (
          <>
            {detail.description && <p>{detail.description}</p>}
            <RadarSources item={detail} siteId={row.site_id} />
            {row.site_id && !row.location_conflict && <a className="rd-globe-link" href={globeUrlForSite(row.site_id)}>View on the main globe ↗</a>}
            {detail.wikipedia_url && /^https?:\/\//i.test(detail.wikipedia_url) && (
              <a className="rd-globe-link" href={detail.wikipedia_url} target="_blank" rel="noopener noreferrer">Wikipedia ↗</a>
            )}
            <details>
              <summary>Record details</summary>
              {row.enrichment_score != null && <p>Data completeness {row.enrichment_score}%</p>}
              {detail.confidence && <p>AI confidence {detail.confidence}</p>}
              {row.aliases?.length > 0 && <p>Also known as {row.aliases.join(', ')}</p>}
              <p>{row.mention_count} mentions · {row.unique_channels} channels</p>
              {canPlot(row) && <p>{row.lat?.toFixed(4)}, {row.lon?.toFixed(4)}</p>}
            </details>
          </>
        )}
        {failure ? <p role="alert">Details unavailable. <button onClick={() => retry(v => v + 1)}>Retry</button></p>
          : !detail && <p>Loading sources…</p>}
      </div>
    </aside>
  )
}

const PAGE_SIZE = 24
const COLUMN_WIDTH = 320
const COLUMN_GAP = 12

interface ResultsProps {
  rows: RadarSummary[]
  selected: string | null
  onSelect: (id: string | null) => void
  onHover: (id: string | null) => void
  seen: Set<string> | null
  hover: string | null
  hidden: boolean
  resetKey: string
  desktopMap: boolean
  onToggleGlobe: () => void
  mobile: boolean
  onReset: () => void
}

const Results = memo(function Results({
  rows, selected, onSelect, onHover, seen, hover, hidden, resetKey, desktopMap, onToggleGlobe, mobile, onReset,
}: ResultsProps) {
  const pane = useRef<HTMLDivElement>(null)
  const grid = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<number | null>(null)
  const focusAfterPage = useRef<number | null>(null)
  const wasHidden = useRef(hidden)
  const [columns, setColumns] = useState(1)
  const [page, setPage] = useState(0)
  const [showTop, setShowTop] = useState(false)
  const pages = Math.ceil(rows.length / PAGE_SIZE)
  const selectedIndex = selected ? rows.findIndex(row => row.id === selected) : -1
  // The map and URL address the complete filtered index, independently of the visible page.
  const currentPage = selectedIndex >= 0 ? Math.floor(selectedIndex / PAGE_SIZE) : Math.max(0, Math.min(page, pages - 1))
  const start = currentPage * PAGE_SIZE
  const visible = rows.slice(start, start + PAGE_SIZE)

  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const width = entry.contentRect.width
      if (width > 0) setColumns(Math.max(1, Math.floor((width + COLUMN_GAP) / (COLUMN_WIDTH + COLUMN_GAP))))
    })
    observer.observe(grid.current!)
    return () => observer.disconnect()
  }, [])

  useLayoutEffect(() => {
    lastFocus.current = null
    setPage(0)
    pane.current!.scrollTop = 0
  }, [resetKey])
  useLayoutEffect(() => {
    if (selectedIndex >= 0 || currentPage !== page) setPage(currentPage)
    pane.current!.scrollTop = 0
  }, [currentPage])
  useLayoutEffect(() => {
    if (hidden) {
      wasHidden.current = true
      return
    }
    const selectedCard = selectedIndex >= 0 ? cardButton(selectedIndex) : null
    if (selectedCard) selectedCard.closest<HTMLElement>('[data-radar-id]')?.scrollIntoView?.({ block: 'nearest' })
    if (wasHidden.current) {
      wasHidden.current = false
      const previous = lastFocus.current == null ? null : cardButton(lastFocus.current)
      const bounds = pane.current!.getBoundingClientRect()
      const inView = (el: HTMLElement) => {
        const rect = el.getBoundingClientRect()
        return rect.bottom > bounds.top && rect.top < bounds.bottom
      }
      const target = selectedCard ?? (previous && (!bounds.height || inView(previous)) ? previous : null)
        ?? [...grid.current!.querySelectorAll<HTMLElement>('[data-radar-open]')].find(inView)
        ?? cardButton(start) ?? pane.current
      target?.focus({ preventScroll: true })
    }
  }, [selectedIndex, hidden, start])
  useLayoutEffect(() => {
    if (focusAfterPage.current != null) {
      cardButton(focusAfterPage.current)?.focus()
      focusAfterPage.current = null
    }
  }, [start])

  function cardButton(index: number) {
    return grid.current?.querySelector<HTMLElement>('[data-row="' + index + '"] [data-radar-open]')
  }
  function changePage(next: number, focus?: number) {
    if (next < 0 || next >= pages) return
    if (selected) onSelect(null)
    focusAfterPage.current = focus ?? null
    lastFocus.current = null
    onHover(null)
    setPage(next)
  }
  function move(event: React.KeyboardEvent, index: number) {
    if (!(event.target as HTMLElement).closest('[data-radar-open]')) return
    const keys: Record<string, number> = {
      ArrowRight: index + 1, ArrowLeft: index - 1, ArrowUp: index - columns,
      ArrowDown: index + columns, Home: 0, End: rows.length - 1,
    }
    if (!Object.prototype.hasOwnProperty.call(keys, event.key)) return
    event.preventDefault()
    const next = Math.max(0, Math.min(rows.length - 1, keys[event.key]))
    const target = Math.floor(next / PAGE_SIZE)
    if (target !== currentPage) changePage(target, next)
    else cardButton(next)?.focus()
  }

  return (
    <div className="radar-split-cards" ref={pane} hidden={hidden} role="group" aria-label="Radar results" tabIndex={-1}
      style={{ ['--radar-column-width' as string]: COLUMN_WIDTH + 'px' }}
      onScroll={e => setShowTop(e.currentTarget.scrollTop > 400)}>
      <div className="radar-results-tools">
        {!mobile && <button className="radar-globe-toggle" onClick={onToggleGlobe}
          title={desktopMap ? 'Hide the globe and widen the list' : 'Show the globe'}>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="12" cy="12" r="10" />
            <line x1="2" y1="12" x2="22" y2="12" />
            <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
          </svg>
          {desktopMap ? 'Hide globe' : 'Show globe'}
        </button>}
        {pages > 1 && <nav aria-label="Results pages" className="lyra-discoveries-filter-chips">
          <button className="news-page-chip" disabled={!currentPage} aria-label="Previous results"
            onClick={() => changePage(currentPage - 1)}>‹ Previous</button>
          <span>{currentPage + 1} / {pages}</span>
          <button className="news-page-chip" disabled={currentPage + 1 >= pages} aria-label="Next results"
            onClick={() => changePage(currentPage + 1)}>Next ›</button>
        </nav>}
      </div>
      <AiNoticeBanner />
      {!rows.length && <div className="news-page-empty">
        No matches. <button className="news-page-chip" onClick={onReset}>Clear filters</button>
      </div>}
      <div className="lyra-discoveries-grid" ref={grid}>
        {Array.from({ length: columns }, (_, column) => (
          <div key={column} className="lyra-discoveries-column">
            {visible.map((row, i) => i % columns === column && (
              <div key={row.id} data-radar-id={row.id} data-row={start + i}
                className={'radar-guest-wrap' + (row.id === hover ? ' is-hovered' : '')}
                onMouseEnter={() => onHover(row.id)} onMouseLeave={() => onHover(null)}
                onFocus={() => { lastFocus.current = start + i; onHover(row.id) }}
                onBlur={() => onHover(null)} onKeyDown={e => move(e, start + i)}>
                {seen && !seen.has(eventKey(row)) && <span className="radar-unread">Unread</span>}
                <RadarGuestCard row={row} selected={selected === row.id} onSelect={onSelect} priority={i < columns} />
              </div>
            ))}
          </div>
        ))}
      </div>
      {showTop && <button className="lyra-scroll-top" aria-label="Scroll to top" onClick={() =>
        pane.current?.scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
      }>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M12 19V5M5 12l7-7 7 7" />
        </svg>
      </button>}
    </div>
  )
})

function useMedia(query: string) {
  const [yes, setYes] = useState(() => matchMedia(query).matches)
  useEffect(() => {
    const media = matchMedia(query)
    const update = () => setYes(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [query])
  return yes
}

const readId = () => new URLSearchParams(location.hash.slice(1)).get('item')
const feedTabs = [['', 'All'], ['new_place', 'New places'], ['new_evidence', 'New evidence']]
const empty: RadarSummary[] = []

export default function RadarDiscover() {
  const [filters, setFilters] = useState(readFilters)
  const [seen, setSeen] = useState(readSeen)
  const [onlyViewport, setOnlyViewport] = useState(false)
  const [viewport, setViewport] = useState<Set<string> | null>(null)
  const [expanded, setExpanded] = useState(false)
  const [hover, setHover] = useState<string | null>(null)
  const [id, setId] = useState(readId)
  const [detailsOpen, setDetailsOpen] = useState(true)
  const [mobileMap, setMobileMap] = useState(false)
  const [mobileScan, setMobileScan] = useState(false)
  const [desktopScan, setDesktopScan] = useState(true)
  const mobile = useMedia('(max-width: 768px)')
  const reduced = useMedia('(prefers-reduced-motion: reduce)')
  const [desktopMap, setDesktopMap] = useState(true)
  const mapActive = mobile ? mobileMap : desktopMap
  const container = useRef<HTMLDivElement>(null)
  const { data, checked, error, refresh } = useIndex()
  const items = data?.items ?? empty

  useEffect(() => {
    const update = () => { setId(readId()); setDetailsOpen(true) }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  const select = useCallback((next: string | null) => {
    setDetailsOpen(true)
    setId(next)
    if (next !== readId()) {
      history.replaceState(null, '', location.pathname + location.search + (next ? '#item=' + encodeURIComponent(next) : ''))
    }
  }, [])

  const index = useMemo(() => prepareSearch(items), [items])
  const filterKey = JSON.stringify(filters)
  const result = useMemo(() => filterIndex(index, filters, seen), [index, filters, seen])
  const points = useMemo(() => result.filter(canPlot), [result])
  const rows = useMemo(() => onlyViewport && viewport
    ? result.filter(row => canPlot(row) && viewport.has(row.id)) : result, [result, onlyViewport, viewport])
  const disputed = useMemo(() => result.filter(row => row.location_conflict).length, [result])
  const categories = useMemo(() => [...new Set(items.flatMap(row => row.top_news_category || []))].sort(), [items])
  const periods = useMemo(() => [...new Set(items.flatMap(row => row.period_name || []))].sort(), [items])
  const selected = useMemo(() => id ? rows.find(r => r.id === id) : undefined, [id, rows])
  const linked = useMemo(() => id ? items.find(r => r.id === id) : undefined, [items, id])
  const scan = mobile ? mobileScan : desktopScan

  function update(patch: Partial<RadarFilters>) {
    const next = { ...filters, ...patch }
    if (JSON.stringify(next) === filterKey) return
    setFilters(next)
    saveLocal(FILTER_KEY, next)
    select(null)
  }
  function reset() {
    setFilters(defaultFilters)
    setOnlyViewport(false)
    setSeen(null)
    saveLocal(FILTER_KEY, null)
    saveLocal(SEEN_KEY, null)
    select(null)
  }
  function closeDetails() {
    const target = mobile && mobileMap ? '[aria-label="Show list"]' : '[data-radar-id] [data-radar-open][aria-pressed=true]'
    container.current?.querySelector<HTMLElement>(target)?.focus({ preventScroll: true })
    select(null)
  }

  function toggleGlobe() {
    if (mobile) {
      setMobileMap(!mobileMap)
      setExpanded(false)
      setDetailsOpen(false)
    } else {
      setDesktopMap(!desktopMap)
    }
    setHover(null)
  }

  return (
    <div className="rd-discover" ref={container}>
      <div className="lyra-discoveries-filters">
        <div className="rd-search">
          <button className="radar-filter-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M4 6h16M4 12h16M4 18h16" />
            </svg>
            Filters
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"
              style={{ transform: expanded ? 'rotate(180deg)' : 'none' }}><path d="M6 9l6 6 6-6" /></svg>
          </button>
          <input type="search" placeholder={mobile ? 'Search places' : 'Search a place, alias or country'}
            aria-label="Search a place, alias or country" value={filters.query} onChange={e => update({ query: e.target.value })} />
          {mobile && <button className="radar-filter-toggle" aria-label="Show map" onClick={toggleGlobe}>Globe</button>}
        </div>
        <div className="lyra-discoveries-filter-chips rd-feeds">
          {feedTabs.map(([key, title]) =>
            <button key={key} className={'news-page-chip' + (filters.event === key ? ' active' : '')}
              data-event={key} aria-pressed={filters.event === key}
              onClick={() => update({ event: key })}>{title}</button>)}
        </div>
        {(!mobile || expanded || filters.since || onlyViewport) && <div className="lyra-discoveries-filter-chips rd-saved">
          <button data-since className={'news-page-chip' + (filters.since ? ' active' : '')}
            aria-pressed={filters.since} disabled={!seen && !filters.since}
            onClick={() => update({ since: !filters.since })}>New since last visit</button>
          {onlyViewport && !mapActive && <button className="news-page-chip active" onClick={() => setOnlyViewport(false)}>
            In map view only ×
          </button>}
          <button data-reset className="news-page-chip" onClick={reset} title="Clear saved filters and last visit on this device">Reset</button>
        </div>}
      </div>
      {expanded && (
        <div className="rd-filters">
          <label>Period<select value={filters.period} onChange={e => update({ period: e.target.value })}>
            <option value="">All periods</option>
            {periods.map(value => <option key={value}>{value}</option>)}
          </select></label>
          <label>Category<select value={filters.category} onChange={e => update({ category: e.target.value })}>
            <option value="">All categories</option>
            {categories.map(value => <option key={value} value={value}>{value.replace(/_/g, ' ')}</option>)}
          </select></label>
          <label>Status<select value={filters.status} onChange={e => update({ status: e.target.value })}>
            <option value="">Any status</option><option value="enriched">Under review</option>
            <option value="promoted">On globe</option>
          </select></label>
          <label>Video sources<select value={filters.sources} onChange={e => update({ sources: e.target.value })}>
            <option value="">Any number</option><option value="none">No videos</option>
            <option value="1">At least one</option><option value="2">Two or more</option>
          </select></label>
          <label className="rd-check"><input type="checkbox" checked={filters.speculative}
            onChange={e => update({ speculative: e.target.checked })} />Include speculative reports</label>
        </div>
      )}
      <div role="status" className="radar-stats">
        {data ? <PageStatsBar items={[
          { value: rows.length, label: 'results' },
          { value: onlyViewport && viewport ? rows.length : points.length, label: 'mapped', sep: '·' },
          ...(!onlyViewport ? [
            { value: disputed, label: 'disputed', sep: '·' as const },
            { value: result.length - points.length - disputed, label: 'unlocated', sep: '·' as const },
          ] : []),
        ]} /> : !error && <div className="news-page-loading">Loading Radar…</div>}
      </div>
      {error && <div className="rd-message" role="alert">
        {checked ? 'Could not refresh. Last checked ' + checked.toLocaleString() : 'Radar unavailable.'}
        <button data-retry onClick={() => refresh(true)}>Retry</button>
      </div>}
      {data && id && !selected && (
        <div className="rd-message" role="alert">
          {linked ? 'This item is hidden by your current filters.' : 'This item is unavailable.'}
          {linked && <button onClick={() => {
            setFilters({ ...defaultFilters, speculative: linked.is_speculative })
            setOnlyViewport(false)
          }}>{linked.is_speculative ? 'Show speculative report' : 'Show item'}</button>}
          <button onClick={() => select(null)}>Dismiss</button>
        </div>
      )}
      {data && <div className={'radar-split-view' + (!mapActive ? ' globe-collapsed' : mobile ? ' radar-full-globe' : '')}>
        <section className="radar-split-map" hidden={!mapActive} aria-label="Interactive radar map"
          onKeyDown={e => { if (mobile && e.key === 'Escape') toggleGlobe() }}>
          {mapActive && <Suspense fallback={<p>Loading globe…</p>}>
            <RadarMap items={points} highlightId={hover} selectedId={selected?.id ?? null}
              onPinItem={select} onHoverItem={setHover} scan={scan && !reduced} onViewport={setViewport} />
          </Suspense>}
          <div className="rd-map-tools">
            {mobile && mobileMap && <button className="radar-filter-toggle" autoFocus aria-label="Show list" onClick={toggleGlobe}>
              ‹ List
            </button>}
            <button className={'news-page-chip' + (onlyViewport ? ' active' : '')}
              disabled={!viewport} aria-pressed={onlyViewport} onClick={() => setOnlyViewport(!onlyViewport)}>
              In map view only
            </button>
            {!reduced && <button className="news-page-chip" aria-pressed={scan}
              onClick={() => mobile ? setMobileScan(!scan) : setDesktopScan(!scan)}>
              {scan ? 'Pause scan' : 'Start scan'}
            </button>}
          </div>
          <div className="radar-event-legend">
            <span className="rd-place">● New places</span>
            <span className="rd-evidence">● New evidence</span>
          </div>
        </section>
        <Results rows={rows} onSelect={select} onHover={setHover} hover={hover} seen={seen} selected={selected?.id ?? null}
          hidden={mobile && mobileMap} resetKey={filterKey + onlyViewport} mobile={mobile} desktopMap={desktopMap}
          onToggleGlobe={toggleGlobe} onReset={reset} />
        {selected && detailsOpen && <Details key={selected.id + data.revision} row={selected} onClose={closeDetails} />}
      </div>}
    </div>
  )
}
