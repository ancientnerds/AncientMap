import { lazy, memo, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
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

const ROW_HEIGHT = 122
const BUFFER = 4

interface ResultsProps {
  rows: RadarSummary[]
  selected: string | null
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
  seen: Set<string> | null
  hover: string | null
  hidden: boolean
  resetKey: string
}

const Results = memo(function Results({ rows, selected, onSelect, onHover, seen, hover, hidden, resetKey }: ResultsProps) {
  const list = useRef<HTMLDivElement>(null)
  const [offset, setOffset] = useState(0)
  const [height, setHeight] = useState(720)
  const [focus, setFocus] = useState(0)
  useLayoutEffect(() => {
    const node = list.current!
    const ro = new ResizeObserver(() => { if (node.clientHeight) setHeight(node.clientHeight) })
    ro.observe(node)
    return () => ro.disconnect()
  }, [])

  useLayoutEffect(() => {
    const node = list.current!
    node.scrollTop = 0
    setOffset(0)
    setFocus(0)
  }, [resetKey])
  useLayoutEffect(() => {
    if (!selected || hidden) return
    const node = list.current!
    const index = rows.findIndex(row => row.id === selected)
    if (index < 0) return
    setFocus(index)
    const top = index * ROW_HEIGHT
    if (top < node.scrollTop || top + ROW_HEIGHT > node.scrollTop + height) {
      node.scrollTop = Math.max(0, top - (height - ROW_HEIGHT) / 2)
      setOffset(node.scrollTop)
    }
  }, [selected, hidden, rows, height])

  const start = Math.max(0, Math.min(rows.length - 1, Math.floor(offset / ROW_HEIGHT)) - BUFFER)
  const end = Math.min(rows.length, start + Math.ceil(height / ROW_HEIGHT) + BUFFER * 2)
  const firstVisible = Math.min(rows.length - 1, Math.floor(offset / ROW_HEIGHT))
  const tabStop = focus >= firstVisible && focus * ROW_HEIGHT < offset + height ? focus : firstVisible
  function move(next: number) {
    const node = list.current!
    const i = Math.max(0, Math.min(next, rows.length - 1))
    setFocus(i)
    if (i * ROW_HEIGHT < node.scrollTop) node.scrollTop = i * ROW_HEIGHT
    if ((i + 1) * ROW_HEIGHT > node.scrollTop + height) node.scrollTop = (i + 1) * ROW_HEIGHT - height
    setOffset(node.scrollTop)
    requestAnimationFrame(() => node.querySelector<HTMLElement>('[data-row="' + i + '"]')?.focus({ preventScroll: true }))
  }
  return (
    <div className="rd-list" ref={list} hidden={hidden} onScroll={e => setOffset(e.currentTarget.scrollTop)}
      role="group" aria-label="Radar results">
      <div style={{ height: rows.length * ROW_HEIGHT, position: 'relative' }}>
        {rows.slice(start, end).map((row, i) => {
          const index = start + i
          const warning = [locationLabel(row), row.is_speculative ? 'Speculative' : ''].filter(Boolean).join(' · ')
          return (
            <button type="button" className={'rd-row' + (row.id === hover ? ' is-hovered' : '')}
              key={row.id} data-radar-id={row.id} data-row={index} aria-pressed={selected === row.id}
              style={{ top: index * ROW_HEIGHT, height: ROW_HEIGHT - 6 }}
              tabIndex={tabStop === index ? 0 : -1}
              onMouseEnter={() => onHover(row.id)} onMouseLeave={() => onHover(null)}
              onFocus={() => setFocus(index)} onClick={() => onSelect(row.id)}
              onKeyDown={e => {
                const keys: Record<string, number> = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: rows.length - 1 }
                if (Object.prototype.hasOwnProperty.call(keys, e.key)) { e.preventDefault(); move(keys[e.key]) }
              }}>
              <span className="rd-row-top">
                <span className={row.event_kind === 'new_place' ? 'rd-place' : 'rd-evidence'}>
                  {kindLabel(row)}{seen && !seen.has(eventKey(row)) ? ' • Unread' : ''}
                </span>
                <span>{formatDate(eventTime(row))}</span>
              </span>
              <strong title={row.display_name}>{row.display_name}</strong>
              <span className="rd-region">{[row.country, row.site_type, row.period_name].filter(Boolean).join(' · ') || 'Region unknown'}</span>
              <span className="rd-row-bottom">{statusLabel(row)} · {sourceLabel(row)}
                {warning && <span className="rd-warning">{warning}</span>}
              </span>
            </button>
          )
        })}
      </div>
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
  const mapActive = !mobile || mobileMap
  const mounted = useRef(false)
  const container = useRef<HTMLDivElement>(null)
  const { data, checked, error, refresh } = useIndex()
  const items = data?.items ?? empty

  useEffect(() => {
    if (mapActive) mounted.current = true
  }, [mapActive])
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
  const switchFocus = useRef(false)
  useLayoutEffect(() => {
    if (!switchFocus.current || mobileMap) return
    switchFocus.current = false
    const selector = selected ? '[data-radar-id][aria-pressed=true]' : '[data-radar-id][tabindex="0"]'
    const target = container.current?.querySelector<HTMLElement>(selector)
    if (target) target.focus({ preventScroll: true })
    else if (selected) {
      // A distant pin must first bring its row into the rendered window.
      const id = requestAnimationFrame(() => container.current?.querySelector<HTMLElement>(selector)?.focus({ preventScroll: true }))
      return () => cancelAnimationFrame(id)
    }
  }, [mobileMap, selected])

  function closeDetails() {
    select(null)
    const target = mobile && mobileMap ? '[aria-label="Show list"]' : '[data-radar-id][aria-pressed=true]'
    container.current?.querySelector<HTMLElement>(target)?.focus({ preventScroll: true })
  }

  return (
    <div className="rd-discover" ref={container}>
      <div className="rd-tools">
        <div className="rd-search">
          <input type="search" placeholder={mobile ? 'Search places' : 'Search a place, alias or country'} aria-label="Search a place, alias or country"
            value={filters.query} onChange={e => update({ query: e.target.value })} />
          <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>Filters {expanded ? '−' : '+'}</button>
          {mobile && <button aria-label={mobileMap ? 'Show list' : 'Show map'}
            onClick={() => {
              switchFocus.current = mobileMap
              setMobileMap(!mobileMap)
              setExpanded(false)
              setDetailsOpen(false)
            }}>{mobileMap ? 'List' : 'Map'}</button>}
        </div>
        <div className="rd-feeds">
          {feedTabs.map(([key, title]) =>
            <button key={key} data-event={key} aria-pressed={filters.event === key}
              onClick={() => update({ event: key })}>{title}</button>)}
        </div>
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
      <div className="rd-tally">
        <div role="status">
          {data ? <><b>{rows.length}</b> results · {onlyViewport && viewport ? rows.length : points.length} mapped
            {!onlyViewport && <> · {disputed} disputed · {result.length - points.length - disputed} unlocated</>}
          </> : !error && 'Loading Radar…'}
        </div>
        <div className="rd-saved">
          <button data-since aria-pressed={filters.since} disabled={!seen && !filters.since}
            onClick={() => update({ since: !filters.since })}>New since last visit</button>
          <button data-reset onClick={reset} title="Clear saved filters and last visit on this device">Reset</button>
        </div>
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
      {data && <div className="rd-split">
        <section className="rd-map" hidden={!mapActive} aria-label="Interactive radar map">
          {(mapActive || mounted.current) &&
            <Suspense fallback={<p>Loading map…</p>}>
              <RadarMap items={points} highlightId={hover} selectedId={selected?.id ?? null}
                onPinItem={select} onHoverItem={setHover} scan={mapActive && scan && !reduced} onViewport={setViewport} />
            </Suspense>}
          <div className="rd-map-tools">
            <button disabled={!viewport} aria-pressed={onlyViewport} onClick={() => setOnlyViewport(!onlyViewport)}>
              In map view only
            </button>
            {!reduced && <button aria-pressed={scan} onClick={() => mobile ? setMobileScan(!scan) : setDesktopScan(!scan)}>
              {scan ? 'Pause scan' : 'Start scan'}
            </button>}
          </div>
        </section>
        <Results rows={rows} onSelect={select} onHover={setHover} hover={hover} seen={seen} selected={selected?.id ?? null}
          hidden={mobile && mobileMap} resetKey={filterKey + onlyViewport} />
        {rows.length === 0 && !(mobile && mobileMap) && <div className="rd-empty">
          No matches. <button onClick={reset}>Clear filters</button>
        </div>}
        {selected && detailsOpen && <Details key={selected.id + data.revision} row={selected} onClose={closeDetails} />}
      </div>}
    </div>
  )
}
