import { useState, useEffect, useMemo, useCallback, useDeferredValue, useRef } from 'react'
import { config } from '../config'
import { CATEGORY_COLORS, PERIOD_ORDER, SORTED_PERIODS, getCategoryColor, getPeriodColor, SOURCE_CONFIG } from '../constants/colors'
import { useAuth } from '../contexts/AuthContext'
import { resolvePeriod } from '../data/sites'
import type { SiteData } from '../data/sites'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import PageHeader from '../components/layout/PageHeader'
import { getCountryFlatFlagUrl } from '../utils/countryFlags'
import { exportCSV, exportJSON, exportGeoJSON, hasUploadChanges, parseCSV, parseJSON, parseGeoJSON, previewUpload, uploadMetadata } from '../utils/exportFormats'
import type { ParsedSite } from '../utils/exportFormats'
import { MetadataBadge } from '../components/metadata/MetadataBadge'
import { CopyButton } from '../components/metadata/CopyButton'
import { viewOnGlobe } from '../components/SiteCard'
import { formatRelativeDate } from '../utils/formatters'
import SiteForm from '../components/SiteForm'
import type { SiteFormValues } from '../components/SiteForm'
import '../styles/db-audit.css'
import { CACHE_BUSTER } from '../constants/buildInfo'
import { rebuildStaticData } from '../utils/staticRebuild'

interface AuditSite {
  id: string
  n: string        // name
  la: number       // lat
  lo: number       // lon
  s: string        // source_id
  t?: string       // site_type
  p?: number       // period_start
  pn?: string      // period_name
  d?: string       // description
  cd?: string      // card_description
  c?: string       // country
  u?: string       // source_url
  i?: string       // thumbnail_url
  eb?: string      // edited_by
  ea?: string      // edited_at (ISO timestamp)
  aud?: string     // last_audited (ISO timestamp)
  cf?: number      // confidence_score (0.0-1.0)
  dc?: { n: number; url: string; title: string; domain: string }[]  // description_citations
  rf?: { u: string; t: string; d: string; k: string }[]            // reference_links
}

type IssueFilter = 'all' | 'no_period' | 'no_type' | 'no_country' | 'suspect_modern' | 'no_desc' | 'no_card_desc' | 'no_source' | 'no_image' | 'no_coords'
type SortColumn = 'name' | 'type' | 'period' | 'country' | 'edited_at' | 'audited' | 'confidence'
type SortDir = 'asc' | 'desc'

const CATEGORY_OPTIONS = Object.keys(CATEGORY_COLORS)
const ROWS_PER_PAGE = 500

interface SnapshotEntry {
  date: string
  file: string
  sites: number
  by_source?: Record<string, number>
}

interface FieldChange { from: string; to: string }
interface ChangedSite { id: string; n: string; fields: Record<string, FieldChange> }
interface QdrantCollection { pg_count: number; qdrant_count: number; delta: number | null; note?: string }

// For chunked collections only an entirely empty index establishes a shortfall.
function collectionDelta(collection: QdrantCollection): number | null {
  if (!collection.note) return collection.delta
  return collection.qdrant_count === 0 ? collection.pg_count : 0
}

function vectorSummary(collections: QdrantCollection[]) {
  let missing = 0
  let extra = 0
  for (const collection of collections) {
    const delta = collectionDelta(collection)
    if (delta == null) return { state: 'offline', label: 'unavailable' }
    if (delta > 0) missing += delta
    if (delta < 0) extra -= delta
  }
  if (!missing && !extra) return { state: 'ok', label: 'OK' }
  return { state: 'stale', label: [missing && `-${missing}`, extra && `+${extra}`].filter(Boolean).join(' / ') }
}
interface DiffSummary {
  added: number; removed: number; changed: number
  fields: Record<string, number>
}
interface DiffResponse {
  from_date: string; to_date: string
  from_count: number; to_count: number
  summary: DiffSummary
  added: AuditSite[]
  removed: AuditSite[]
  changed: ChangedSite[]
}

interface PendingEdit {
  original: AuditSite
  edited: AuditSite
  changes: ReturnType<typeof editChanges>
}

type EditValue = string | null | [number, number]

// The review and the write use the same fields. Unchanged values can come
// from an older snapshot, so only reviewed differences belong in the request.
const EDIT_FIELDS = {
  title: { label: 'Name', read: site => site.n },
  category: { label: 'Type', read: site => site.t ?? '' },
  period: { label: 'Period', read: site => resolvePeriod(site.pn, site.p) },
  description: { label: 'Description', read: site => site.d || null },
  coordinates: { label: 'Coords', read: site => [site.lo, site.la] },
  sourceUrl: { label: 'Source URL', read: site => site.u || null },
  country: { label: 'Country', read: site => site.c || null },
} satisfies Record<string, { label: string; read: (site: AuditSite) => EditValue }>

function editChanges(original: AuditSite, edited: AuditSite) {
  const display = (value: EditValue) => Array.isArray(value) ? `${value[1]}, ${value[0]}` : value ?? ''
  return Object.entries(EDIT_FIELDS).flatMap(([field, { label, read }]) => {
    const oldVal = display(read(original))
    const value = read(edited)
    const newVal = display(value)
    return oldVal === newVal ? [] : [{ field, label, oldVal, newVal, value }]
  })
}

// Fields listed together are one value. Sent alone, one coordinate would join a live one nobody
// reviewed, a period would take its first year, a hero image would lose its credit, and a credit
// without its image would not be saved.
const UPLOAD_VALUES: (keyof ParsedSite)[][] = [
  ['name'], ['lat', 'lon'], ['site_type'], ['period_name', 'period_start'], ['country'], ['description'],
  ['source_url'], ['thumbnail_url'], ['card_description'], ['confidence_score'],
  ['hero_url', 'hero_attribution_url'],
]

// The server keeps every live value an update leaves out. The table may show a snapshot, which is
// older and cuts long descriptions, so a value that is unchanged here must not reach the live row.
function uploadRow(row: ParsedSite) {
  const values = row._status === 'insert'
    ? UPLOAD_VALUES
    : UPLOAD_VALUES.filter(fields => fields.some(field => row._changedFields?.includes(field)))
  const sent = values.flat()
  return {
    ...Object.fromEntries(sent.map(field => [field, row[field]])),
    // The numbers in a new description refer to the citations of the same file.
    description_citations: sent.includes('description')
      ? row.description_citations
      : uploadMetadata(row, 'description_citations'),
    reference_links: uploadMetadata(row, 'reference_links'),
    existing_id: row._matchedId,
  }
}

function hasPeriodIssue(s: AuditSite) { return !s.pn && s.p == null }
function hasTypeIssue(s: AuditSite) { return !s.t }
function hasCountryIssue(s: AuditSite) { return !s.c }
function isSuspectModern(s: AuditSite) { return s.p != null && s.p > 1500 }
function hasDescIssue(s: AuditSite) { return !s.d }
function hasCardDescIssue(s: AuditSite) { return !s.cd }
function hasSourceIssue(s: AuditSite) { return !s.u }
function hasImageIssue(s: AuditSite) { return !s.i }
function hasCoordsIssue(s: AuditSite) { return s.la === 0 && s.lo === 0 }

const CONF_BUCKETS = ['High (0.9+)', 'Medium (0.7–0.9)', 'Low (0.5–0.7)', 'Very Low (<0.5)', 'None'] as const
function confBucket(cf?: number): string {
  if (cf == null) return 'None'
  if (cf >= 0.9) return 'High (0.9+)'
  if (cf >= 0.7) return 'Medium (0.7–0.9)'
  if (cf >= 0.5) return 'Low (0.5–0.7)'
  return 'Very Low (<0.5)'
}
function confColor(cf?: number): string {
  if (cf == null) return '#666'
  if (cf >= 0.9) return '#22c55e'
  if (cf >= 0.7) return '#eab308'
  if (cf >= 0.5) return '#f97316'
  return '#ef4444'
}

// ─── Multi-select dropdown ───────────────────────────────────────────────────
function MultiSelect({ label, options, selected, onChange, colorFn }: {
  label: string
  options: string[]
  selected: Set<string>
  onChange: (s: Set<string>) => void
  colorFn?: (v: string) => string | undefined
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  // Close on outside click
  useEffect(() => {
    if (!open) return
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  const filtered = search
    ? options.filter(o => o.toLowerCase().includes(search.toLowerCase()))
    : options

  const allSelected = selected.size === 0
  const count = selected.size

  const toggle = (val: string) => {
    const next = new Set(selected)
    if (next.has(val)) next.delete(val)
    else next.add(val)
    onChange(next)
  }

  return (
    <div className="db-multiselect" ref={ref}>
      <button
        className={`db-multiselect-trigger ${count > 0 ? 'has-selection' : ''}`}
        onClick={() => setOpen(!open)}
      >
        <span className="db-multiselect-label">{label}:</span>
        <span className="db-multiselect-value">
          {allSelected ? 'All' : count === 1 ? [...selected][0] : `${count} selected`}
        </span>
        <span className="db-multiselect-arrow">{open ? '\u25B4' : '\u25BE'}</span>
      </button>
      {open && (
        <div className="db-multiselect-panel">
          {options.length > 6 && (
            <input
              className="db-multiselect-search"
              placeholder="Search..."
              value={search}
              onChange={e => setSearch(e.target.value)}
              autoFocus
            />
          )}
          <div className="db-multiselect-actions">
            <button onClick={() => onChange(new Set())}>All</button>
            <button onClick={() => onChange(new Set(options))}>Select All</button>
            {count > 0 && <button onClick={() => onChange(new Set())}>Clear</button>}
          </div>
          <div className="db-multiselect-list">
            {filtered.map(opt => {
              const color = colorFn?.(opt)
              return (
                <label key={opt} className="db-multiselect-item">
                  <input
                    type="checkbox"
                    checked={selected.has(opt)}
                    onChange={() => toggle(opt)}
                  />
                  {color && <span className="db-multiselect-dot" style={{ background: color }} />}
                  <span>{opt}</span>
                </label>
              )
            })}
            {filtered.length === 0 && <div className="db-multiselect-empty">No matches</div>}
          </div>
        </div>
      )}
    </div>
  )
}

// Scroll-arrow helper: hides native scrollbar, shows red chevron arrows
function useScrollArrows() {
  const ref = useRef<HTMLDivElement>(null)
  const [left, setLeft] = useState(false)
  const [right, setRight] = useState(false)
  const update = useCallback(() => {
    const el = ref.current
    if (!el) return
    setLeft(el.scrollLeft > 1)
    setRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 1)
  }, [])
  useEffect(() => {
    const el = ref.current
    if (!el) return
    update()
    el.addEventListener('scroll', update)
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => { el.removeEventListener('scroll', update); ro.disconnect() }
  }, [update])
  const scroll = useCallback((dir: 'left' | 'right') => {
    const el = ref.current
    if (!el) return
    el.scrollBy({ left: dir === 'left' ? -el.clientWidth * 0.7 : el.clientWidth * 0.7, behavior: 'smooth' })
  }, [])
  return { ref, canLeft: left, canRight: right, scroll }
}

async function requireAuditSuccess(response: Response) {
  if (response.ok) return
  const error = await response.json().catch(() => null)
  const detail = error?.detail
  const message = Array.isArray(detail)
    ? detail.map(issue => issue?.msg).filter(Boolean).join(', ')
    : typeof detail === 'string' ? detail : detail?.message
  throw new Error(message || `HTTP ${response.status}`)
}

async function createAuditSnapshot(token: string, description: string) {
  const res = await fetch(
    `${config.api.baseUrl}/sites/snapshots/create?description=${encodeURIComponent(description)}`,
    {
      method: 'POST',
      headers: { 'Authorization': `Bearer ${token}` },
    }
  )
  await requireAuditSuccess(res)
  const data = await res.json()
  if (!data.snapshot_id || !Number.isInteger(data.row_count)) {
    throw new Error('Snapshot not confirmed. Check the undo history before trying again.')
  }
  return data
}

function SnapshotType({ type }: { type: string }) {
  return <span className={`db-snapshot-type db-snapshot-type-${type || 'unknown'}`}>{type?.toUpperCase() || '—'}</span>
}

// ─── Main component ──────────────────────────────────────────────────────────
export default function DbAuditPage() {
  const { user, token } = useAuth()
  const isFounder = !!user?.is_founder

  const [storedSites, setSites] = useState<AuditSite[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // Hero image status
  type HeroStatus = Record<string, { path: string; original_url: string; attribution_url: string }>
  const [heroStatus, setHeroStatus] = useState<{ complete: boolean; images: HeroStatus }>({ complete: false, images: {} })
  const [heroPopup, setHeroPopup] = useState<{ siteId: string; rect: DOMRect } | null>(null)
  const [heroImageUrl, setHeroImageUrl] = useState('')
  const [heroAttrUrl, setHeroAttrUrl] = useState('')
  const [heroSaving, setHeroSaving] = useState(false)
  const [heroError, setHeroError] = useState('')
  const heroPopoverRef = useRef<HTMLDivElement>(null)
  // Filters & sort
  const [searchQuery, setSearchQuery] = useState('')
  // Das Suchfeld bleibt an searchQuery gebunden, die Tabelle an den
  // aufgeschobenen Wert: sonst filtert jeder Tastendruck synchron ueber die
  // ganze Liste, und die Eingabe wartet auf das Rendern der Tabelle. Gemessen
  // am 04.10.2026 auf /db.html: db·INP p75 1956 ms an genau diesem Input,
  // db·LCP p75 4284 ms an table.db-table. useDeferredValue haelt den Tastendruck
  // sofort; die Tabelle holt auf, sobald React Zeit hat.
  const deferredSearchQuery = useDeferredValue(searchQuery)
  const [activeIssue, setActiveIssue] = useState<IssueFilter>('all')
  const [typeFilters, setTypeFilters] = useState<Set<string>>(new Set())
  const [countryFilters, setCountryFilters] = useState<Set<string>>(new Set())
  const [periodFilters, setPeriodFilters] = useState<Set<string>>(new Set())
  const [editedByFilters, setEditedByFilters] = useState<Set<string>>(new Set())
  const [confFilters, setConfFilters] = useState<Set<string>>(new Set())
  const [sortColumn, setSortColumn] = useState<SortColumn>('name')
  const [sortDir, setSortDir] = useState<SortDir>('asc')

  // Pagination
  const [visibleRows, setVisibleRows] = useState(ROWS_PER_PAGE)

  // Inline editing
  const [editingCell, setEditingCell] = useState<{ id: string; field: 'type' | 'period' | 'country' } | null>(null)
  const [editValue, setEditValue] = useState('')

  // Modal editing
  const [editModalSite, setEditModalSite] = useState<AuditSite | null>(null)
  const [modalFormValues, setModalFormValues] = useState<SiteFormValues | null>(null)
  // Expanded descriptions
  const [expandedRows, setExpandedRows] = useState<Set<string>>(new Set())

  // Site popup
  const [popupSite, setPopupSite] = useState<SiteData | null>(null)

  // Source filter
  const [sourceFilter, setSourceFilter] = useState('all')

  // Version snapshots (per-source)
  const [manifest, setSnapshots] = useState<SnapshotEntry[] | null>()
  const snapshots = manifest ?? []
  const [sourceVersions, setSourceVersions] = useState<Record<string, string>>({
    ancient_nerds: 'latest', lyra: 'latest', ancient_nerds_community: 'latest',
  })
  // The versions the rows on screen come from. They differ from sourceVersions until a switch has
  // loaded, and are empty while the rows of an upload are missing.
  const [shownVersions, setShownVersions] = useState<Record<string, string>>({})
  const [activePins, setActivePins] = useState<Record<string, string> | null>()
  const publicPin = activePins?.[sourceFilter]
  // Why the rows on screen cannot show whether a site exists by now, or null for the live database.
  // The API answers the 'latest' version of a pinned source from its snapshot file.
  const notLive = useCallback((source: string) => {
    const version = shownVersions[source]
    if (!version) return 'The table is reloading after an upload. Choose the file again once it is up to date.'
    if (version !== 'latest') return `Not in the version of ${version}. Open the current version to add new sites.`
    if (!activePins) return 'Not on screen, and the pin status is unknown. Reload the page to add new sites.'
    if (activePins[source]) return `Not in the public version, pinned to ${activePins[source]}. Unpin it to add new sites.`
    return null
  }, [shownVersions, activePins])
  const showsLiveDatabase = Object.keys(sourceVersions).every(source => !notLive(source))
  const [pinLoading, setPinLoading] = useState<string | null>(null)

  // DB Snapshots (from API)
  const [dbSnapshots, setDbSnapshots] = useState<{ id: string; created_at: string; created_by: string; description: string; snapshot_type: string; row_count: number; source_id: string | null; site_names: string[] }[] | null>()
  const [historyRevision, setHistoryRevision] = useState(0)

  // Snapshot preview (undo diff)
  interface SnapshotFieldDiff { field: string; current: string | null; restore_to: string | null }
  interface SnapshotSitePreview { site_id: string; name: string; status: 'changed' | 'unchanged' | 'deleted'; fields: SnapshotFieldDiff[] }
  interface SnapshotPreview {
    snapshot_id: string
    created_at: string
    created_by: string
    description: string
    snapshot_type: string
    source_id: string | null
    row_count: number
    sites: SnapshotSitePreview[]
    changed_count: number
    unchanged_count: number
    deleted_count: number
    remove_sites?: Pick<SnapshotSitePreview, 'site_id' | 'name'>[]
  }
  const [snapshotPreview, setSnapshotPreview] = useState<SnapshotPreview | null>(null)
  const [snapshotPreviewLoading, setSnapshotPreviewLoading] = useState(false)
  const restoreCount = snapshotPreview && snapshotPreview.changed_count + snapshotPreview.deleted_count
  const removeCount = snapshotPreview?.remove_sites?.length

  // Pending edits (edit session)
  const [pendingEdits, setPendingEdits] = useState<Map<string, PendingEdit>>(new Map())
  const sites = useMemo(() => pendingEdits.size
    ? storedSites.map(site => pendingEdits.get(site.id)?.edited ?? site)
    : storedSites, [storedSites, pendingEdits])
  const [showReviewModal, setShowReviewModal] = useState(false)
  const [committing, setCommitting] = useState(false)

  // Site edit history
  interface HistoryChange { field: string; before: string | null; after: string | null }
  interface HistoryEntry { date: string; by: string; description: string; type: string; changes: HistoryChange[] }
  const [historyModal, setHistoryModal] = useState<{ siteId: string; siteName: string; history: HistoryEntry[] } | null>(null)
  const [historyLoading, setHistoryLoading] = useState(false)

  // Upload
  const [showUploadModal, setShowUploadModal] = useState(false)
  const [uploadParsed, setUploadParsed] = useState<ParsedSite[]>([])
  const [uploadFileName, setUploadFileName] = useState('')
  const [uploadTarget, setUploadTarget] = useState('ancient_nerds')
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState({ sent: 0, total: 0, phase: '' })
  const [uploadMarkAudited, setUploadMarkAudited] = useState(false)
  const [uploadCreateSnapshot, setUploadCreateSnapshot] = useState(true)
  const [uploadFieldFilter, setUploadFieldFilter] = useState<string | null>(null)
  const uploadReader = useRef<FileReader | null>(null)
  useEffect(() => () => { uploadReader.current?.abort() }, [])

  const [creatingSnapshot, setCreatingSnapshot] = useState(false)

  // Image column expand state
  const [expandedImgs, setExpandedImgs] = useState<Set<string>>(new Set())
  const [allImgsExpanded, setAllImgsExpanded] = useState(false)

  // Toast notification
  const [statusMsg, setStatusMsg] = useState('')
  const statusTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const showToast = useCallback((msg: string) => {
    setStatusMsg(msg)
    if (statusTimer.current) clearTimeout(statusTimer.current)
    statusTimer.current = setTimeout(() => setStatusMsg(''), 4000)
  }, [])

  // Qdrant sync
  interface QdrantReindex { running: boolean; started_at: string | null; collection: string | null; last_completed_at: string | null; last_duration_seconds: number | null; last_result: string | null }
  interface QdrantEmpires { empire_count: number; boundary_count: number }
  interface QdrantAutoReindex { enabled: boolean; next_run_utc: string | null }
  interface QdrantStatus { qdrant_available: boolean; collections: { sites: QdrantCollection; news: QdrantCollection; transcripts: QdrantCollection; articles: QdrantCollection; empires: QdrantCollection; research: QdrantCollection; film_facts: QdrantCollection }; empires: QdrantEmpires; reindex: QdrantReindex; auto_reindex?: QdrantAutoReindex }
  const [qdrantStatus, setQdrantStatus] = useState<QdrantStatus | null>()
  const qdrantSummary = qdrantStatus?.reindex.running
    ? { state: 'indexing', label: 'indexing...' }
    : qdrantStatus?.qdrant_available
      ? vectorSummary(Object.values(qdrantStatus.collections))
      : { state: 'offline', label: 'offline' }
  const qdrantDisplayNames: Record<string, string> = {
    sites: 'Sites',
    news: 'Stories',
    transcripts: 'Transcripts',
    articles: 'Journals',
    empires: 'Empires',
    research: 'Research Papers',
    film_facts: 'Film Facts',
  }
  const [qdrantOpen, setQdrantOpen] = useState(false)
  const qdrantRef = useRef<HTMLDivElement>(null)

  // Diff viewer
  const [showDiffModal, setShowDiffModal] = useState(false)
  const [diffData, setDiffData] = useState<DiffResponse | null>(null)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')
  const [diffFrom, setDiffFrom] = useState('')
  const [diffTo, setDiffTo] = useState('')
  const [expandedDiffRows, setExpandedDiffRows] = useState<Set<string>>(new Set())
  const [diffChangedOpen, setDiffChangedOpen] = useState(true)
  const [diffAddedOpen, setDiffAddedOpen] = useState(true)
  const [diffRemovedOpen, setDiffRemovedOpen] = useState(true)

  const versionScroll = useScrollArrows()
  const statsScroll = useScrollArrows()

  // Refresh file snapshot manifest
  const manifestRequest = useRef<AbortController>()
  const refreshFileSnapshots = useCallback(async () => {
    manifestRequest.current?.abort()
    const request = manifestRequest.current = new AbortController()
    try {
      const res = await fetch(`${config.api.baseUrl}/snapshots/?${CACHE_BUSTER}`, { signal: request.signal })
      await requireAuditSuccess(res)
      const data = await res.json()
      if (!request.signal.aborted) setSnapshots(Array.isArray(data.snapshots) ? data.snapshots : null)
    } catch {
      if (!request.signal.aborted) setSnapshots(null)
    }
  }, [])

  // Fetch DB snapshots (undo history). Declared before any action that
  // creates a snapshot so those actions can refresh the listing.
  const refreshDbSnapshots = useCallback(() => setHistoryRevision(n => n + 1), [])
  useEffect(() => {
    setDbSnapshots(undefined)
    if (!isFounder) return
    const controller = new AbortController()
    const { signal } = controller
    const url = sourceFilter !== 'all'
      ? `${config.api.baseUrl}/sites/snapshots?source_id=${sourceFilter}&${CACHE_BUSTER}`
      : `${config.api.baseUrl}/sites/snapshots?${CACHE_BUSTER}`
    fetch(url, { signal })
      .then(async res => {
        await requireAuditSuccess(res)
        const data = await res.json()
        if (!signal.aborted) setDbSnapshots(Array.isArray(data.snapshots) ? data.snapshots : null)
      })
      .catch(() => { if (!signal.aborted) setDbSnapshots(null) })
    return () => controller.abort()
  }, [isFounder, historyRevision, sourceFilter])

  // Creates one unified snapshot (DB record for rollback + file for audit
  // page date-pin UI). Hits POST /sites/snapshots/create with no source_id.
  const createFileSnapshot = useCallback(async () => {
    if (!token || creatingSnapshot) return
    setCreatingSnapshot(true)
    try {
      const description = `Manual snapshot ${new Date().toISOString()}`
      const data = await createAuditSnapshot(token, description)
      showToast(`Snapshot created (${data.row_count} sites)`)
      refreshDbSnapshots()
      await refreshFileSnapshots()
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Failed to create snapshot')
    } finally {
      setCreatingSnapshot(false)
    }
  }, [token, creatingSnapshot, refreshFileSnapshots, refreshDbSnapshots, showToast])

  // Fetch snapshot manifest + active pins on mount
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    void refreshFileSnapshots()
    fetch(`${config.api.baseUrl}/snapshots/pins?${CACHE_BUSTER}`, { signal })
      .then(async res => {
        await requireAuditSuccess(res)
        const data: { pins: Record<string, { snapshot_date: string }> } = await res.json()
        const pins: Record<string, string> = {}
        for (const [sid, info] of Object.entries(data.pins)) {
          if (!info.snapshot_date) throw new Error('Invalid public pin')
          pins[sid] = info.snapshot_date
        }
        if (!signal.aborted) setActivePins(pins)
      })
      .catch(() => { if (!signal.aborted) setActivePins(null) })
    return () => {
      controller.abort()
      manifestRequest.current?.abort()
    }
  }, [refreshFileSnapshots])

  // Fetch hero image status
  useEffect(() => {
    (async () => {
      try {
        const res = await fetch(`${config.api.baseUrl}/wiki-images/hero-status?${CACHE_BUSTER}`)
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const images: HeroStatus = await res.json()
        setHeroStatus(prev => ({ complete: true, images: { ...images, ...prev.images } }))
      } catch (error) {
        console.warn('Hero status unavailable:', error)
      }
    })()
  }, [])

  // Close hero popover on outside click
  useEffect(() => {
    if (!heroPopup) return
    const handler = (e: MouseEvent) => {
      if (heroPopoverRef.current && !heroPopoverRef.current.contains(e.target as Node)) {
        setHeroPopup(null)
        setHeroError('')
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [heroPopup])

  // Fetch sites (per-source: live or from snapshot)
  const hasFetched = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    void (async () => {
      // Only show full-page spinner on initial load, not on snapshot switches
      if (!hasFetched.current) setLoading(true)
      setError('')
      try {
        const allSites: AuditSite[] = []

        // Group sources by their selected version to avoid duplicate snapshot fetches
        const byVersion: Record<string, string[]> = {}
        for (const [sid, ver] of Object.entries(sourceVersions)) {
          if (!byVersion[ver]) byVersion[ver] = []
          byVersion[ver].push(sid)
        }

        for (const [ver, sources] of Object.entries(byVersion)) {
          if (ver === 'latest') {
            // Fetch live from API
            const params = sources.map(s => `source=${s}`).join('&')
            const res = await fetch(`${config.api.baseUrl}/sites/all?${params}&limit=100000&${CACHE_BUSTER}`, { signal })
            if (!res.ok) throw new Error(`HTTP ${res.status}`)
            const data = await res.json()
            allSites.push(...data.sites)
          } else {
            // Fetch from snapshot, filter by source
            const res = await fetch(`${config.api.baseUrl}/snapshots/${ver}.json`, { signal })
            if (!res.ok) throw new Error(`HTTP ${res.status}`)
            const data = await res.json()
            const snapSites: AuditSite[] = data.sites
            const sourceSet = new Set(sources)
            allSites.push(...snapSites.filter(s => sourceSet.has(s.s)))
          }
        }

        if (!signal.aborted) {
          setSites(allSites)
          setShownVersions(sourceVersions)
        }
      } catch (e: unknown) {
        if (signal.aborted) return
        const message = e instanceof Error ? e.message : 'Failed to load sites'
        // Rows of the version asked for stay usable. Rows of another version would be mislabelled.
        const reloading = Object.entries(sourceVersions).every(([source, version]) => shownVersions[source] === version)
        if (reloading) alert(`Could not reload the sites (${message}). The table keeps the rows it had.`)
        else setError(message)
      } finally {
        if (!signal.aborted) {
          if (!hasFetched.current) setLoading(false)
          hasFetched.current = true
        }
      }
    })()
    return () => controller.abort()
  }, [sourceVersions])

  // Poll for live updates every 30s (only sources set to 'latest')
  useEffect(() => {
    const liveSources = Object.entries(sourceVersions)
      .filter(([, ver]) => ver === 'latest')
      .map(([sid]) => sid)
    if (liveSources.length === 0) return

    const controller = new AbortController()
    const interval = setInterval(async () => {
      try {
        const params = liveSources.map(s => `source=${s}`).join('&')
        const res = await fetch(`${config.api.baseUrl}/sites/all?${params}&limit=100000&${CACHE_BUSTER}`, { signal: controller.signal })
        if (!res.ok) return
        const data = await res.json()
        if (controller.signal.aborted || !Array.isArray(data.sites)) return
        const freshLive: AuditSite[] = data.sites
        // Replace only live-source sites, keep snapshot-sourced sites intact
        const liveSet = new Set(liveSources)
        setSites(prev => {
          // Compare whole rows: card texts, images, audit marks and links change without the edit
          // time. Equal data keeps the list, because a new one closes the opened table pages.
          const shown = prev.filter(s => liveSet.has(s.s))
          if (JSON.stringify(shown) === JSON.stringify(freshLive)) return prev
          return [...prev.filter(s => !liveSet.has(s.s)), ...freshLive]
        })
      } catch { /* silent — next poll will retry */ }
    }, 30_000)
    return () => { controller.abort(); clearInterval(interval) }
  }, [sourceVersions])

  // ─── Qdrant sync widget ─────────────────────────────────────────────────────
  const statusRequest = useRef<AbortController>()
  const refreshQdrantStatus = useCallback(async () => {
    statusRequest.current?.abort()
    const request = statusRequest.current = new AbortController()
    try {
      const res = await fetch(`${config.api.baseUrl}/vector-sync/status`, { signal: request.signal })
      await requireAuditSuccess(res)
      const data = await res.json()
      if (!request.signal.aborted) setQdrantStatus(data?.collections && data.reindex ? data : null)
    } catch {
      if (!request.signal.aborted) setQdrantStatus(null)
    }
  }, [])

  const reindexRunning = !!qdrantStatus?.reindex.running
  useEffect(() => {
    refreshQdrantStatus()
    const interval = setInterval(refreshQdrantStatus, reindexRunning ? 5_000 : 30_000)
    return () => {
      clearInterval(interval)
      statusRequest.current?.abort()
    }
  }, [refreshQdrantStatus, reindexRunning])

  // Close dropdown on outside click
  useEffect(() => {
    if (!qdrantOpen) return
    const handler = (e: MouseEvent) => {
      if (qdrantRef.current && !qdrantRef.current.contains(e.target as Node)) setQdrantOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [qdrantOpen])

  const handleReindex = async (collection?: string, rebuild?: boolean) => {
    if (!confirm(`Reindex ${collection || 'all'} vectors${rebuild ? ' (full rebuild)' : ''}?`)) return
    try {
      const res = await fetch(`${config.api.baseUrl}/vector-sync/reindex`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ collection: collection || null, rebuild: rebuild || false }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }))
        alert(err.detail || 'Reindex failed')
        return
      }
      refreshQdrantStatus()
    } catch { alert('Failed to start reindex') }
  }

  // Compute stats (respect source filter)
  const stats = useMemo(() => {
    const base = sourceFilter !== 'all' ? sites.filter(s => s.s === sourceFilter) : sites
    const total = base.length
    const no_period = base.filter(hasPeriodIssue).length
    const no_type = base.filter(hasTypeIssue).length
    const no_country = base.filter(hasCountryIssue).length
    const suspect_modern = base.filter(isSuspectModern).length
    const no_desc = base.filter(hasDescIssue).length
    const no_card_desc = base.filter(hasCardDescIssue).length
    const no_source = base.filter(hasSourceIssue).length
    const no_image = base.filter(hasImageIssue).length
    const no_coords = base.filter(hasCoordsIssue).length
    return { total, no_period, no_type, no_country, suspect_modern, no_desc, no_card_desc, no_source, no_image, no_coords }
  }, [sites, sourceFilter])

  // Unique filter values
  const uniqueTypes = useMemo(() =>
    Array.from(new Set(sites.map(s => s.t).filter(Boolean) as string[])).sort()
  , [sites])

  const uniqueCountries = useMemo(() =>
    Array.from(new Set(sites.map(s => s.c).filter(Boolean) as string[])).sort()
  , [sites])

  const uniquePeriods = useMemo(() =>
    Array.from(new Set(sites.map(s => resolvePeriod(s.pn, s.p)).filter(v => v && v !== 'Unknown')))
      .sort((a, b) => (PERIOD_ORDER[a] ?? 99) - (PERIOD_ORDER[b] ?? 99))
  , [sites])

  const uniqueEditedBy = useMemo(() =>
    Array.from(new Set(sites.map(s => s.eb || 'initial'))).sort()
  , [sites])

  // Are any filters active?
  const hasActiveFilters = activeIssue !== 'all' || typeFilters.size > 0 || countryFilters.size > 0 ||
    periodFilters.size > 0 || editedByFilters.size > 0 || confFilters.size > 0 || searchQuery !== '' || sourceFilter !== 'all'

  const clearAllFilters = useCallback(() => {
    setActiveIssue('all')
    setTypeFilters(new Set())
    setCountryFilters(new Set())
    setPeriodFilters(new Set())
    setEditedByFilters(new Set())
    setConfFilters(new Set())
    setSearchQuery('')
    setSourceFilter('all')
  }, [])

  // Filtered & sorted sites
  const filteredSites = useMemo(() => {
    let result = sites

    // Source filter
    if (sourceFilter !== 'all') result = result.filter(s => s.s === sourceFilter)

    // Issue filter
    if (activeIssue === 'no_period') result = result.filter(hasPeriodIssue)
    else if (activeIssue === 'no_type') result = result.filter(hasTypeIssue)
    else if (activeIssue === 'no_country') result = result.filter(hasCountryIssue)
    else if (activeIssue === 'suspect_modern') result = result.filter(isSuspectModern)
    else if (activeIssue === 'no_desc') result = result.filter(hasDescIssue)
    else if (activeIssue === 'no_card_desc') result = result.filter(hasCardDescIssue)
    else if (activeIssue === 'no_source') result = result.filter(hasSourceIssue)
    else if (activeIssue === 'no_image') result = result.filter(hasImageIssue)
    else if (activeIssue === 'no_coords') result = result.filter(hasCoordsIssue)

    // Multi-select dropdown filters
    if (typeFilters.size > 0) result = result.filter(s => typeFilters.has(s.t || ''))
    if (countryFilters.size > 0) result = result.filter(s => countryFilters.has(s.c || ''))
    if (periodFilters.size > 0) result = result.filter(s => periodFilters.has(resolvePeriod(s.pn, s.p)))
    if (editedByFilters.size > 0) result = result.filter(s => editedByFilters.has(s.eb || 'initial'))
    if (confFilters.size > 0) result = result.filter(s => confFilters.has(confBucket(s.cf)))

    // Search
    if (deferredSearchQuery) {
      const q = deferredSearchQuery.toLowerCase()
      result = result.filter(s => s.n.toLowerCase().includes(q))
    }

    // Sort
    result = [...result].sort((a, b) => {
      let cmp = 0
      switch (sortColumn) {
        case 'name': cmp = a.n.localeCompare(b.n); break
        case 'type': cmp = (a.t || '').localeCompare(b.t || ''); break
        case 'period': cmp = (PERIOD_ORDER[resolvePeriod(a.pn, a.p)] ?? 99) - (PERIOD_ORDER[resolvePeriod(b.pn, b.p)] ?? 99); break
        case 'country': cmp = (a.c || '').localeCompare(b.c || ''); break
        case 'edited_at': {
          const ta = a.ea ? new Date(a.ea).getTime() : 0
          const tb = b.ea ? new Date(b.ea).getTime() : 0
          cmp = ta - tb
          break
        }
        case 'audited': {
          const aa = a.aud ? new Date(a.aud).getTime() : 0
          const ab = b.aud ? new Date(b.aud).getTime() : 0
          cmp = aa - ab
          break
        }
        case 'confidence': cmp = (a.cf ?? -1) - (b.cf ?? -1); break
      }
      return sortDir === 'asc' ? cmp : -cmp
    })

    return result
  }, [sites, sourceFilter, activeIssue, typeFilters, countryFilters, periodFilters, editedByFilters, confFilters, deferredSearchQuery, sortColumn, sortDir])

  // Reset pagination when filters change
  useEffect(() => { setVisibleRows(ROWS_PER_PAGE) }, [filteredSites])

  const displayedSites = useMemo(() => filteredSites.slice(0, visibleRows), [filteredSites, visibleRows])
  const hasMore = visibleRows < filteredSites.length

  // Inline edit handlers
  const startInlineEdit = useCallback((site: AuditSite, field: 'type' | 'period' | 'country') => {
    setEditingCell({ id: site.id, field })
    if (field === 'type') setEditValue(site.t || '')
    else if (field === 'period') setEditValue(resolvePeriod(site.pn, site.p))
    else setEditValue(site.c || '')
  }, [])

  // Inline and modal edits share one baseline, including when a field is reverted.
  const queueEdit = useCallback((site: AuditSite, edited: AuditSite) => {
    setPendingEdits(prev => {
      const original = prev.get(site.id)?.original ?? site
      const changes = editChanges(original, edited)
      const next = new Map(prev)
      if (changes.length) next.set(site.id, { original, edited, changes })
      else next.delete(site.id)
      return next
    })
  }, [])

  const commitInlineEdit = useCallback(() => {
    if (!editingCell) return
    const site = sites.find(s => s.id === editingCell.id)
    if (site) {
      const field = { type: 't', period: 'pn', country: 'c' }[editingCell.field]
      queueEdit(site, { ...site, [field]: editValue })
    }
    setEditingCell(null)
  }, [editingCell, editValue, sites, queueEdit])

  const cancelInlineEdit = useCallback(() => setEditingCell(null), [])

  // Modal edit handlers
  const openEditModal = useCallback((site: AuditSite) => {
    setEditModalSite(site)
    setModalFormValues(null)
  }, [])

  const deleteSite = useCallback(async (site: AuditSite) => {
    if (!token) return
    if (!confirm(`Delete "${site.n}"?\n\nThis cannot be undone.`)) return
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/${site.id}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` },
      })
      await requireAuditSuccess(res)
      showToast(`Deleted "${site.n}"`)
      setSourceVersions(v => ({ ...v }))
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Delete failed')
    }
  }, [token, showToast])

  const saveModal = useCallback(() => {
    if (!editModalSite || !modalFormValues?.validCoords) return
    const [lon, lat] = modalFormValues.validCoords
    queueEdit(editModalSite, {
      ...editModalSite,
      n: modalFormValues.name,
      d: modalFormValues.description || undefined,
      la: lat,
      lo: lon,
      t: modalFormValues.category || undefined,
      pn: modalFormValues.period,
      c: modalFormValues.country || undefined,
      u: modalFormValues.sourceUrl || undefined,
    })
    setEditModalSite(null)
  }, [editModalSite, modalFormValues, queueEdit])

  // Sort handler
  const handleSort = useCallback((col: SortColumn) => {
    if (sortColumn === col) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortColumn(col); setSortDir(col === 'edited_at' || col === 'audited' || col === 'confidence' ? 'desc' : 'asc') }
  }, [sortColumn])

  const sortArrow = (col: SortColumn) =>
    sortColumn === col ? (sortDir === 'asc' ? ' \u25B2' : ' \u25BC') : ''

  // Toggle expanded description
  const toggleExpand = useCallback((id: string) => {
    setExpandedRows(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  // Export handlers
  const handleExportCSV = useCallback(() => exportCSV(filteredSites), [filteredSites])
  const handleExportJSON = useCallback(() => exportJSON(filteredSites), [filteredSites])
  const handleExportGeoJSON = useCallback(() => exportGeoJSON(filteredSites), [filteredSites])

  // Discard all pending edits — reload from server
  const discardAllEdits = useCallback(() => {
    if (!confirm(`Discard ${pendingEdits.size} pending change${pendingEdits.size !== 1 ? 's' : ''}? This cannot be undone.`)) return
    setPendingEdits(new Map())
    // Force re-fetch by toggling sourceVersions identity
    setSourceVersions(v => ({ ...v }))
  }, [pendingEdits.size])

  // Pin/unpin a source to a snapshot version
  const handleSetPin = useCallback(async (sourceId: string, snapDate: string | null) => {
    if (!token) return
    const action = snapDate ? `Pin ${sourceId} to ${snapDate}?` : `Unpin ${sourceId} to live?`
    if (!confirm(`${action}\n\nThis affects the public globe — all visitors will see this version.`)) return
    setPinLoading(sourceId)
    try {
      const res = await fetch(`${config.api.baseUrl}/snapshots/pins/${sourceId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ snapshot_date: snapDate }),
      })
      await requireAuditSuccess(res)
      // Update local pins state
      setActivePins(prev => {
        const next = { ...prev }
        if (snapDate) next[sourceId] = snapDate
        else delete next[sourceId]
        return next
      })
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Pin failed')
    } finally {
      setPinLoading(null)
    }
  }, [token])

  // Commit all pending edits via batch-update
  const commitAllEdits = useCallback(async () => {
    if (!token || pendingEdits.size === 0) return
    setCommitting(true)
    try {
      const updates = Array.from(pendingEdits.values(), ({ edited, changes }) => ({
        id: edited.id,
        changes: Object.fromEntries(changes.map(({ field, value }) => [field, value])),
      }))
      const res = await fetch(`${config.api.baseUrl}/sites/batch-update`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify(updates),
      })
      await requireAuditSuccess(res)
      const result = await res.json()
      if (result.updated !== updates.length || !result.snapshot_id) {
        throw new Error('Commit not confirmed. Check the undo history before trying again.')
      }
      // Reload the authoritative editor and timestamp, respecting pinned sources.
      // The committed values stay on screen until that answer is in.
      setSites(prev => prev.map(site => pendingEdits.get(site.id)?.edited ?? site))
      setSourceVersions(prev => ({ ...prev }))
      setPendingEdits(new Map())
      setShowReviewModal(false)
      refreshDbSnapshots()
      refreshFileSnapshots()
      showToast(`Committed ${result.updated} edits. Snapshot: ${result.snapshot_id.slice(0, 8)}`)
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Commit failed')
    } finally {
      setCommitting(false)
    }
  }, [token, pendingEdits, refreshDbSnapshots, refreshFileSnapshots, showToast])

  const closeUpload = useCallback(() => {
    uploadReader.current?.abort()
    uploadReader.current = null
    setShowUploadModal(false)
    setUploadParsed([])
    setUploadFileName('')
    setUploadMarkAudited(false)
    setUploadCreateSnapshot(true)
    setUploadFieldFilter(null)
  }, [])

  // Both the picker and drag-and-drop use the same parser and error path.
  const processUploadFile = useCallback((file: File) => {
    const ext = file.name.split('.').pop()?.toLowerCase()
    const parse = ext === 'csv' ? parseCSV : ext === 'geojson' ? parseGeoJSON : ext === 'json' ? parseJSON : null
    if (!parse) {
      alert('Select a CSV, JSON or GeoJSON file.')
      return
    }

    const reader = new FileReader()
    uploadReader.current = reader
    setUploadFileName(file.name)
    setUploadParsed([])
    setUploadFieldFilter(null)

    const failed = (message: string) => {
      uploadReader.current = null
      setUploadFileName('')
      alert(file.name + ': ' + message)
    }
    reader.onerror = () => {
      if (reader === uploadReader.current) failed(reader.error?.message ?? 'Could not read the file')
    }
    reader.onload = () => {
      if (reader !== uploadReader.current) return
      try {
        const parsed = parse(reader.result as string)
        if (!parsed.length) throw new Error('No sites found in the file')
        const rows = previewUpload(parsed, storedSites, uploadTarget)
        const refused = notLive(uploadTarget)
        setUploadParsed(rows.map(row => refused && row._status === 'insert' ? { ...row, _status: 'error', _error: refused } : row))
        uploadReader.current = null
      } catch (error) {
        failed(error instanceof Error ? error.message : String(error))
      }
    }
    reader.readAsText(file)
  }, [storedSites, notLive, uploadTarget])

  const handleUploadFile = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    processUploadFile(file)
  }, [processUploadFile])

  const [uploadDragOver, setUploadDragOver] = useState(false)
  const handleUploadDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setUploadDragOver(false)
    const file = e.dataTransfer.files?.[0]
    if (!file) return
    processUploadFile(file)
  }, [processUploadFile])

  // Commit upload — sends in chunks to avoid timeouts
  const CHUNK_SIZE = 10
  const commitUpload = useCallback(async () => {
    if (!token || uploadParsed.length === 0) return
    setUploading(true)
    try {
      const allSites = uploadParsed.filter(hasUploadChanges).map(uploadRow)

      const total = allSites.length
      const conflicts = allSites.some(site => site.existing_id && pendingEdits.has(site.existing_id))
      if (conflicts && !confirm('This upload will discard pending edits on the same sites. Continue?')) return
      const remainingEdits = new Map(pendingEdits)
      let totalInserted = 0
      let totalUpdated = 0
      const allErrors: string[] = []

      // Create ONE unified snapshot (DB + file) before any uploads. Abort
      // the upload if the snapshot fails — otherwise changes are
      // unrollbackable (the case that bit us on 2026-04-24).
      if (uploadCreateSnapshot) {
        setUploadProgress({ sent: 0, total, phase: 'Creating snapshot of current state...' })
        const description = `Before upload to ${uploadTarget} (${total} sites)`
        await createAuditSnapshot(token, description)
      }

      // Upload in chunks (no per-chunk snapshots — already snapshotted above)
      const chunks: typeof allSites[] = []
      for (let i = 0; i < total; i += CHUNK_SIZE) {
        chunks.push(allSites.slice(i, i + CHUNK_SIZE))
      }

      let stopped = false
      for (let ci = 0; ci < chunks.length; ci++) {
        const sent = Math.min((ci + 1) * CHUNK_SIZE, total)
        setUploadProgress({
          sent: ci * CHUNK_SIZE,
          total,
          phase: `Uploading batch ${ci + 1}/${chunks.length}`,
        })

        try {
          const res = await fetch(`${config.api.baseUrl}/sites/batch-upload`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
            body: JSON.stringify({
              sites: chunks[ci],
              target_source: uploadTarget,
              create_snapshot: false,  // snapshot already created above
            }),
          })
          await requireAuditSuccess(res)
          const result = await res.json()
          if (![result.inserted, result.updated].every(n => Number.isInteger(n) && n >= 0)
              || !Array.isArray(result.errors)
              || result.inserted + result.updated + result.errors.length !== chunks[ci].length) {
            throw new Error('Upload not confirmed. Check the database before trying again.')
          }
          if (!result.errors.length) {
            for (const site of chunks[ci]) {
              if (site.existing_id) remainingEdits.delete(site.existing_id)
            }
          }
          totalInserted += result.inserted
          totalUpdated += result.updated
          for (const issue of result.errors) allErrors.push(`${issue.name}: ${issue.error}`)
          if (result.snapshot_error) allErrors.push('Snapshot failed: ' + result.snapshot_error)
          if (result.reflinks_errors) allErrors.push(`${result.reflinks_errors} reference links failed to save`)

          setUploadProgress({ sent, total, phase: `Batch ${ci + 1}/${chunks.length} done` })
        } catch (error) {
          if (ci === 0) throw error
          // Previous requests committed independently. Never offer to submit those inserts again.
          allErrors.push(`Stopped at batch ${ci + 1}: ${error instanceof Error ? error.message : String(error)}`)
          stopped = true
          break
        }
      }

      // Mark all sites in this source as audited if checkbox was checked
      let auditedCount: number | null = null
      if (uploadMarkAudited && !stopped) {
        setUploadProgress({ sent: total, total, phase: 'Marking sites as audited...' })
        try {
          const auditRes = await fetch(`${config.api.baseUrl}/sites/mark-audited`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
            body: JSON.stringify({ source_id: uploadTarget }),
          })
          await requireAuditSuccess(auditRes)
          const auditResult = await auditRes.json()
          if (!Number.isInteger(auditResult.marked)) throw new Error('Missing audit count')
          auditedCount = auditResult.marked
        } catch (error) {
          // The upload already committed. Report this step separately and rebuild the data.
          allErrors.push('Marking sites as audited failed: ' + (error instanceof Error ? error.message : String(error)))
        }
      }

      // Rebuild the static data (file snapshot for the version history, hub list, image
      // index) as a background job - it takes ~4 min, so the modal does not wait for it.
      // The version list reloads when the job is done.
      void rebuildStaticData(config.api.baseUrl, token)
        .then((state) => {
          refreshFileSnapshots()
          showToast(state === 'ok' ? 'Static data rebuilt' : `Static rebuild ended: ${state}`)
        })
        .catch((e: unknown) => {
          console.error('Static rebuild error:', e)
          showToast('Static rebuild failed - see the console')
        })

      closeUpload()
      refreshDbSnapshots()
      refreshFileSnapshots()
      const msg = `Upload ${stopped ? 'incomplete' : 'complete'}: ${totalInserted} inserted, ${totalUpdated} updated` +
        (auditedCount != null ? ` — ${auditedCount} sites marked as audited` : '')
      if (allErrors.length) alert([msg, ...allErrors].join('\n'))
      else showToast(msg)
      // Only confirmed updates can supersede an unsaved edit.
      if (remainingEdits.size !== pendingEdits.size) setPendingEdits(remainingEdits)
      // Until the reload answers, the table lacks the new rows and could offer them again.
      setShownVersions({})
      setSourceVersions(v => ({ ...v }))
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Upload failed')
    } finally {
      setUploading(false)
      setUploadProgress({ sent: 0, total: 0, phase: '' })
    }
  }, [token, uploadParsed, uploadTarget, uploadMarkAudited, uploadCreateSnapshot, pendingEdits, closeUpload, refreshDbSnapshots, refreshFileSnapshots, showToast])

  // Fetch edit history for a site
  const fetchSiteHistory = useCallback(async (siteId: string, siteName: string) => {
    if (!isFounder || !token) return
    setHistoryLoading(true)
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/${siteId}/history?${CACHE_BUSTER}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
      await requireAuditSuccess(res)
      const data = await res.json()
      if (!Array.isArray(data.history)) throw new Error('Site history unavailable')
      setHistoryModal({ siteId, siteName, history: data.history })
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Failed to load history')
    } finally {
      setHistoryLoading(false)
    }
  }, [isFounder, token])

  const previewDbSnapshot = useCallback(async (snapshotId: string) => {
    if (!isFounder || !token) return
    setSnapshotPreviewLoading(true)
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/snapshots/${snapshotId}/preview?${CACHE_BUSTER}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
      await requireAuditSuccess(res)
      const data: SnapshotPreview = await res.json()
      if (data.snapshot_id !== snapshotId || !Array.isArray(data.sites)
        || ![data.changed_count, data.deleted_count, data.unchanged_count].every(n => Number.isInteger(n) && n >= 0)
        || (data.remove_sites !== undefined && !Array.isArray(data.remove_sites))) {
        throw new Error('Invalid snapshot preview')
      }
      setSnapshotPreview(data)
    } catch (e: unknown) {
      alert(e instanceof Error ? e.message : 'Preview failed')
    } finally {
      setSnapshotPreviewLoading(false)
    }
  }, [isFounder, token])

  // Restore a DB snapshot (called from preview modal only)
  const restoreDbSnapshot = useCallback(async (snapshotId: string) => {
    if (!token || snapshotPreviewLoading) return
    setSnapshotPreviewLoading(true)
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/snapshots/${snapshotId}/restore`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
      })
      await requireAuditSuccess(res)
      setSnapshotPreview(null)
      setPendingEdits(new Map())
      setSourceVersions(v => ({ ...v }))
      refreshDbSnapshots()
    } catch (e: unknown) {
      setSnapshotPreview(null)
      alert(e instanceof Error ? e.message : 'Restore failed')
    } finally {
      setSnapshotPreviewLoading(false)
    }
  }, [token, refreshDbSnapshots, snapshotPreviewLoading])

  // Diff: open compare modal with defaults
  const openDiffModal = useCallback(() => {
    if (snapshots.length < 2) return
    setDiffFrom(snapshots[1].date) // second most recent
    setDiffTo(snapshots[0].date)   // most recent
    setDiffData(null)
    setDiffError('')
    setExpandedDiffRows(new Set())
    setDiffAddedOpen(true)
    setDiffRemovedOpen(true)
    setShowDiffModal(true)
  }, [snapshots])

  // Diff: fetch comparison data
  const fetchDiff = useCallback(async () => {
    if (!diffFrom || !diffTo) return
    setDiffLoading(true)
    setDiffError('')
    try {
      const res = await fetch(`${config.api.baseUrl}/snapshots/diff?from=${diffFrom}&to=${diffTo}`)
      await requireAuditSuccess(res)
      const data: DiffResponse = await res.json()
      setDiffData(data)
      setExpandedDiffRows(new Set())
      setDiffAddedOpen(true)
      setDiffRemovedOpen(true)
    } catch (e: unknown) {
      setDiffError(e instanceof Error ? e.message : 'Failed to load diff')
    } finally {
      setDiffLoading(false)
    }
  }, [diffFrom, diffTo])

  // Toggle a changed row's expansion
  const toggleDiffRow = useCallback((id: string) => {
    setExpandedDiffRows(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  // Open site popup
  const openPopup = useCallback((s: AuditSite) => {
    setPopupSite({
      id: s.id,
      title: s.n,
      location: s.c || '',
      category: s.t || '',
      period: resolvePeriod(s.pn, s.p),
      periodStart: s.p ?? null,
      description: s.d || '',
      image: s.i || undefined,
      sourceUrl: s.u || undefined,
      sourceId: s.s,
      coordinates: [s.lo, s.la],
      descriptionCitations: s.dc || undefined,
      referenceLinks: s.rf?.map(r => ({ url: r.u, title: r.t, domain: r.d, kind: r.k })),
    })
  }, [])

  // Set hero image handler
  const handleSetHero = useCallback(async () => {
    if (!heroPopup || !token || !heroImageUrl) return
    setHeroSaving(true)
    setHeroError('')
    try {
      const res = await fetch(`${config.api.baseUrl}/wiki-images/${heroPopup.siteId}/set-hero`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ image_url: heroImageUrl, attribution_url: heroAttrUrl }),
      })
      await requireAuditSuccess(res)
      const data = await res.json()
      const sid = heroPopup.siteId
      const hero = { path: data.path, original_url: heroImageUrl, attribution_url: heroAttrUrl }
      setHeroStatus(prev => ({ ...prev, images: { ...prev.images, [sid]: hero } }))
      setHeroPopup(null)
      setHeroImageUrl('')
      setHeroAttrUrl('')
      setHeroError('')
    } catch (e: unknown) {
      setHeroError(e instanceof Error ? e.message : 'Failed to set hero')
    } finally {
      setHeroSaving(false)
    }
  }, [heroPopup, token, heroImageUrl, heroAttrUrl])

  const openHeroPopup = useCallback((siteId: string, e: React.MouseEvent<HTMLTableCellElement>) => {
    if (!isFounder) return
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
    setHeroPopup({ siteId, rect })
    const existing = heroStatus.images[siteId]
    setHeroImageUrl(existing?.original_url || '')
    setHeroAttrUrl(existing?.attribution_url || '')
    setHeroError('')
  }, [isFounder, heroStatus])

  if (loading) {
    return (
      <div className="db-page">
        <div className="db-loading">Loading sites...</div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="db-page">
        <div className="db-error">{error}</div>
      </div>
    )
  }

  return (
    <div className="db-page">
      {/* Toast notification */}
      {statusMsg && (
        <div className="db-toast" onClick={() => setStatusMsg('')}><span className="db-toast-led" />{statusMsg}</div>
      )}
      {/* Header */}
      <PageHeader
        hideLyra
        currentPage="db"
        rightSection={
        <>
          {/* Qdrant sync widget */}
          {qdrantStatus === null && <span className="db-qdrant-pill db-qdrant-offline">Qdrant status unavailable</span>}
          {qdrantStatus && (
            <div className="db-qdrant-widget" ref={qdrantRef}>
              <button
                className={`db-qdrant-pill db-qdrant-${qdrantSummary.state}`}
                onClick={() => setQdrantOpen(o => !o)}
              >
                {qdrantStatus.reindex.running
                  ? <span className="db-qdrant-spinner" />
                  : <span className="db-qdrant-dot" />}
                <span>Qdrant: {qdrantSummary.label}</span>
              </button>
              {qdrantOpen && (
                <div className="db-qdrant-dropdown">
                  <div className="db-qdrant-section-title">Collection Counts</div>
                  {(['sites', 'news', 'transcripts', 'articles', 'empires', 'research', 'film_facts'] as const).map(col => {
                    const c = qdrantStatus.collections[col]
                    const delta = qdrantStatus.qdrant_available ? collectionDelta(c) : null
                    return (
                      <div key={col} className="db-qdrant-row">
                        <span className="db-qdrant-col-name">{qdrantDisplayNames[col] || col}</span>
                        {delta == null ? (
                          <span className="db-qdrant-counts">
                            <span title="Qdrant">Unavailable</span>
                            <span className="db-qdrant-sep">/</span>
                            <span title="Sources">{c.pg_count.toLocaleString()}</span>
                          </span>
                        ) : c.note ? (
                          <>
                            <span className="db-qdrant-counts">
                              <span title="Sources">{c.pg_count.toLocaleString()}</span>
                            </span>
                            {c.qdrant_count > 0 ? (
                              <span className="db-qdrant-note" title={c.note}>{c.qdrant_count.toLocaleString()} chunks</span>
                            ) : delta > 0 ? (
                              <span className="db-qdrant-delta stale">-{delta.toLocaleString()}</span>
                            ) : null}
                          </>
                        ) : (
                          <>
                            <span className="db-qdrant-counts">
                              <span title="Qdrant">{c.qdrant_count.toLocaleString()}</span>
                              <span className="db-qdrant-sep">/</span>
                              <span title="PostgreSQL">{c.pg_count.toLocaleString()}</span>
                            </span>
                            {delta !== 0 && (
                              <span className={`db-qdrant-delta ${delta > 0 ? 'stale' : 'over'}`}>
                                {delta > 0 ? `-${delta.toLocaleString()}` : `+${Math.abs(delta).toLocaleString()}`}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    )
                  })}
                  {qdrantStatus.reindex.last_completed_at ? (
                    <div className="db-qdrant-meta">
                      Last indexed {formatRelativeDate(qdrantStatus.reindex.last_completed_at)}
                      {qdrantStatus.reindex.last_duration_seconds != null && ` (${qdrantStatus.reindex.last_duration_seconds}s)`}
                      {qdrantStatus.reindex.last_result && qdrantStatus.reindex.last_result !== 'success' && (
                        <span className="db-qdrant-fail"> — {qdrantStatus.reindex.last_result}</span>
                      )}
                    </div>
                  ) : (
                    <div className="db-qdrant-meta" style={{ color: '#f59e0b' }}>Never synced</div>
                  )}
                  {qdrantStatus.auto_reindex?.enabled && qdrantStatus.auto_reindex?.next_run_utc && (
                    <div className="db-qdrant-meta">
                      Next auto-sync {formatRelativeDate(qdrantStatus.auto_reindex.next_run_utc)}
                    </div>
                  )}
                  {qdrantStatus.auto_reindex && !qdrantStatus.auto_reindex.enabled && (
                    <div className="db-qdrant-meta" style={{ color: '#ef4444' }}>Auto-sync scheduler is dead</div>
                  )}
                  {qdrantStatus.reindex.running && (
                    <div className="db-qdrant-meta">
                      Indexing {qdrantStatus.reindex.collection}
                      {qdrantStatus.reindex.started_at && ` — started ${formatRelativeDate(qdrantStatus.reindex.started_at)}`}
                    </div>
                  )}
                  {isFounder && !qdrantStatus.reindex.running && (
                    <div className="db-qdrant-actions">
                      <button onClick={() => handleReindex()}>Reindex All</button>
                      <button onClick={() => handleReindex('sites')}>Sites</button>
                      <button onClick={() => handleReindex('news')}>Stories</button>
                      <button onClick={() => handleReindex('transcripts')}>Transcripts</button>
                      <button onClick={() => handleReindex('articles')}>Journals</button>
                      <button onClick={() => handleReindex('empires')}>Empires</button>
                      <button onClick={() => handleReindex('research')}>Research</button>
                      <button onClick={() => handleReindex('film_facts')}>Film facts</button>
                      <button onClick={() => handleReindex(undefined, true)}>Rebuild All</button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
          {isFounder && (
            <button className="db-upload-btn" onClick={() => setShowUploadModal(true)}>
              Upload
            </button>
          )}
          {isFounder ? (
            <span className="db-auth-badge db-auth-unlocked">Founder</span>
          ) : user ? (
            <span className="db-auth-badge">View Only</span>
          ) : (
            <a className="db-unlock-btn" href={`${config.api.baseUrl}/auth/discord?return_to=${encodeURIComponent(window.location.pathname + window.location.search)}`}>
              Sign in
            </a>
          )}
        </>
      }>
        <span className="page-header-title">Database</span>
        <div className="db-source-badge" style={sourceFilter !== 'all' ? {
          borderColor: SOURCE_CONFIG[sourceFilter]?.color,
          background: SOURCE_CONFIG[sourceFilter]?.color + '15',
        } : undefined}>
          <span className="db-source-dot" style={{
            background: sourceFilter !== 'all' ? SOURCE_CONFIG[sourceFilter]?.color : 'var(--text-secondary)'
          }} />
          <select value={sourceFilter} onChange={e => setSourceFilter(e.target.value)}>
            <option value="all">All Databases</option>
            {Object.entries(SOURCE_CONFIG).map(([id, cfg]) => (
              <option key={id} value={id}>{cfg.name}</option>
            ))}
          </select>
        </div>
        {snapshots.length >= 2 && (
          <button className="db-compare-btn" onClick={openDiffModal}>Compare</button>
        )}
      </PageHeader>

      {/* Snapshot version panel — always visible when a specific source is selected */}
      {sourceFilter !== 'all' && (
        <div className="db-version-panel">
          <div className="db-version-panel-header">
            <span className="db-version-panel-label">Database Snapshots</span>
            <span className="db-version-panel-count">
              {manifest === undefined ? 'Loading...' : manifest === null ? 'Snapshots unavailable'
                : `${manifest.length} snapshot${manifest.length !== 1 ? 's' : ''}`}
            </span>
          </div>
          <div className="db-scroll-wrap">
            {versionScroll.canLeft && <button className="db-scroll-arrow left" onClick={() => versionScroll.scroll('left')} aria-label="Scroll left"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="7 1.5 3 5 7 8.5" /></svg></button>}
            <div className="db-version-cards" ref={versionScroll.ref}>
            {/* Live card */}
            <div
              className={`db-version-card ${Object.values(sourceVersions).every(v => v === 'latest') ? 'active' : ''}`}
              onClick={() => setSourceVersions({ ancient_nerds: 'latest', lyra: 'latest', ancient_nerds_community: 'latest' })}
            >
              <div className="db-version-card-top">
                <span className="db-version-card-badge db-version-live">PUBLIC</span>
                <span className="db-version-card-title">Current public version</span>
              </div>
              <div className="db-version-card-meta">
                {activePins === undefined ? 'Loading...' : activePins === null ? 'Pin status unavailable'
                  : publicPin ? `Pinned to ${publicPin}` : 'Live database'}
              </div>
            </div>
            {/* Create snapshot button */}
            {isFounder && (
              <button
                className="db-version-card db-version-card-create"
                onClick={createFileSnapshot}
                disabled={creatingSnapshot}
                title="Create snapshot of current DB state"
              >
                {creatingSnapshot ? '...' : '+'}
              </button>
            )}
            {/* Snapshot cards */}
            {snapshots.map(s => {
              const parts = s.date.split('_')
              const d = new Date(parts[0] + 'T' + (parts[1] ? `${parts[1].slice(0,2)}:${parts[1].slice(2,4)}:${parts[1].slice(4,6)}Z` : '00:00:00Z'))
              const dateStr = d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
              const timeStr = parts[1] ? d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : ''
              const isActive = Object.values(sourceVersions).some(v => v === s.date)
              const isPinned = !!activePins && Object.values(activePins).some(p => p === s.date)
              const sourceSummary = Object.entries(s.by_source || {})
                .filter(([, count]) => count > 0)
                .map(([sid, count]) => `${SOURCE_CONFIG[sid]?.abbr || sid}: ${count.toLocaleString()}`)
                .join(' / ')

              return (
                <div
                  key={s.date}
                  className={`db-version-card ${isActive ? 'active' : ''}`}
                  onClick={() => setSourceVersions({ ancient_nerds: s.date, lyra: s.date, ancient_nerds_community: s.date })}
                  title={`Snapshot from ${d.toISOString()}`}
                >
                  <div className="db-version-card-top">
                    {isPinned && <span className="db-version-card-badge db-version-pinned">PUBLIC</span>}
                    <span className="db-version-card-title">{dateStr} {timeStr}</span>
                    <span className="db-version-card-ago">{formatRelativeDate(d.toISOString())}</span>
                  </div>
                  <div className="db-version-card-meta">
                    {s.sites.toLocaleString()} sites{sourceSummary ? ` (${sourceSummary})` : ''}
                  </div>
                  {isActive && isFounder && (
                    <button
                      className={`db-version-card-pin${isPinned ? ' pinned' : ''}`}
                      onClick={e => { e.stopPropagation(); for (const sid of Object.keys(SOURCE_CONFIG)) handleSetPin(sid, isPinned ? null : s.date) }}
                      disabled={pinLoading != null || !activePins}
                      title={isPinned ? 'Unpin from public' : 'Set as public'}
                    >
                      {pinLoading ? '·' : isPinned ? 'Unpin' : 'Set public'}
                    </button>
                  )}
                </div>
              )
            })}
          </div>
            {versionScroll.canRight && <button className="db-scroll-arrow right" onClick={() => versionScroll.scroll('right')} aria-label="Scroll right"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="3 1.5 7 5 3 8.5" /></svg></button>}
          </div>
        </div>
      )}

      {/* Undo history — shows checkpoints to restore */}
      {isFounder && dbSnapshots === null && <div role="status">Undo history unavailable.</div>}
      {isFounder && dbSnapshots && dbSnapshots.length > 0 && (
        <details className="db-snapshots-panel">
          <summary className="db-snapshots-summary">Undo History ({dbSnapshots.length} checkpoint{dbSnapshots.length !== 1 ? 's' : ''})</summary>
          <div className="db-snapshots-list">
            {dbSnapshots.map(snap => {
              const dt = new Date(snap.created_at)
              const dateStr = dt.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
              const timeStr = dt.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
              return (
                <div key={snap.id} className="db-snapshot-card">
                  <div className="db-snapshot-row-top">
                    <SnapshotType type={snap.snapshot_type} />
                    <span className="db-snapshot-desc">{snap.description}</span>
                    <span className="db-snapshot-actions">
                      <button className="db-btn db-btn-restore" onClick={() => previewDbSnapshot(snap.id)} disabled={snapshotPreviewLoading} title="Preview changes and restore">Restore</button>
                    </span>
                  </div>
                  <div className="db-snapshot-row-detail">
                    <span className="db-snapshot-detail-item" title={dt.toISOString()}>
                      <span className="db-snapshot-detail-label">When</span>
                      {dateStr} {timeStr} ({formatRelativeDate(snap.created_at)})
                    </span>
                    <span className="db-snapshot-detail-item">
                      <span className="db-snapshot-detail-label">By</span>
                      {snap.created_by || '—'}
                    </span>
                    <span className="db-snapshot-detail-item">
                      <span className="db-snapshot-detail-label">Sites</span>
                      {snap.row_count} site{snap.row_count !== 1 ? 's' : ''}
                    </span>
                  </div>
                  {snap.site_names.length > 0 && (
                    <div className="db-snapshot-sites">
                      {snap.site_names.slice(0, 10).map((name, i) => (
                        <span key={i} className="db-snapshot-site-tag">{name}</span>
                      ))}
                      {snap.site_names.length > 10 && (
                        <span className="db-snapshot-site-more">+{snap.site_names.length - 10} more</span>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </details>
      )}

      {/* Stats */}
      <div className="db-scroll-wrap">
        {statsScroll.canLeft && <button className="db-scroll-arrow left" onClick={() => statsScroll.scroll('left')} aria-label="Scroll left"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="7 1.5 3 5 7 8.5" /></svg></button>}
        <div className="db-stats" ref={statsScroll.ref}>
        <button
          className={`db-stat-card ${activeIssue === 'all' ? 'active' : ''}`}
          onClick={() => setActiveIssue('all')}
        >
          <span className="db-stat-value">{stats.total}</span>
          <span className="db-stat-label">Total</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_period' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_period' ? 'all' : 'no_period')}
        >
          <span className="db-stat-value">{stats.no_period}</span>
          <span className="db-stat-label">No Period</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_type' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_type' ? 'all' : 'no_type')}
        >
          <span className="db-stat-value">{stats.no_type}</span>
          <span className="db-stat-label">No Type</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_country' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_country' ? 'all' : 'no_country')}
        >
          <span className="db-stat-value">{stats.no_country}</span>
          <span className="db-stat-label">No Country</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'suspect_modern' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'suspect_modern' ? 'all' : 'suspect_modern')}
        >
          <span className="db-stat-value">{stats.suspect_modern}</span>
          <span className="db-stat-label">Suspect Modern</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_desc' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_desc' ? 'all' : 'no_desc')}
        >
          <span className="db-stat-value">{stats.no_desc}</span>
          <span className="db-stat-label">No Desc</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_card_desc' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_card_desc' ? 'all' : 'no_card_desc')}
        >
          <span className="db-stat-value">{stats.no_card_desc}</span>
          <span className="db-stat-label">No Card Desc</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_source' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_source' ? 'all' : 'no_source')}
        >
          <span className="db-stat-value">{stats.no_source}</span>
          <span className="db-stat-label">No Source URL</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_image' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_image' ? 'all' : 'no_image')}
        >
          <span className="db-stat-value">{stats.no_image}</span>
          <span className="db-stat-label">No Image</span>
        </button>
        <button
          className={`db-stat-card issue ${activeIssue === 'no_coords' ? 'active' : ''}`}
          onClick={() => setActiveIssue(activeIssue === 'no_coords' ? 'all' : 'no_coords')}
        >
          <span className="db-stat-value">{stats.no_coords}</span>
          <span className="db-stat-label">No Coords</span>
        </button>
        </div>
        {statsScroll.canRight && <button className="db-scroll-arrow right" onClick={() => statsScroll.scroll('right')} aria-label="Scroll right"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="3 1.5 7 5 3 8.5" /></svg></button>}
      </div>

      {/* Filters */}
      <div className="db-filters">
        <MultiSelect
          label="Type"
          options={uniqueTypes}
          selected={typeFilters}
          onChange={setTypeFilters}
          colorFn={v => getCategoryColor(v)}
        />
        <MultiSelect
          label="Country"
          options={uniqueCountries}
          selected={countryFilters}
          onChange={setCountryFilters}
        />
        <MultiSelect
          label="Period"
          options={uniquePeriods}
          selected={periodFilters}
          onChange={setPeriodFilters}
          colorFn={v => getPeriodColor(v)}
        />
        <MultiSelect
          label="Edited By"
          options={uniqueEditedBy}
          selected={editedByFilters}
          onChange={setEditedByFilters}
        />
        <MultiSelect
          label="Confidence"
          options={[...CONF_BUCKETS]}
          selected={confFilters}
          onChange={setConfFilters}
          colorFn={v => v === 'High (0.9+)' ? '#22c55e' : v === 'Medium (0.7–0.9)' ? '#eab308' : v === 'Low (0.5–0.7)' ? '#f97316' : v === 'Very Low (<0.5)' ? '#ef4444' : '#666'}
        />
        <div className="db-filter-group">
          <div className="db-search-wrap">
            <input
              type="text"
              placeholder="Search by name..."
              value={searchQuery}
              onChange={e => setSearchQuery(e.target.value)}
            />
            {searchQuery && (
              <button className="db-search-clear" onClick={() => setSearchQuery('')}>&times;</button>
            )}
          </div>
        </div>
        <div className="db-filter-right">
          <div className="db-export-group">
            <button className="db-export-btn" onClick={handleExportCSV}>CSV</button>
            <button className="db-export-btn" onClick={handleExportJSON}>JSON</button>
            <button className="db-export-btn" onClick={handleExportGeoJSON}>GeoJSON</button>
          </div>
          {hasActiveFilters && (
            <button className="db-clear-filters" onClick={clearAllFilters}>
              Clear All
            </button>
          )}
          <span className="db-filter-count">{filteredSites.length} sites</span>
        </div>
      </div>

      {/* Table */}
      <div className="db-table-wrap">
        <table className="db-table">
          <thead>
            <tr>
              <th className="db-th" onClick={() => handleSort('name')}>Name{sortArrow('name')}</th>
              <th className="db-th db-th-nosort">Coords</th>
              <th className="db-th" onClick={() => handleSort('type')}>Category{sortArrow('type')}</th>
              <th className="db-th" onClick={() => handleSort('period')}>Period{sortArrow('period')}</th>
              <th className="db-th" onClick={() => handleSort('country')}>Country{sortArrow('country')}</th>
              <th className="db-th db-th-nosort" title="Game card description (200 chars)">Card</th>
              <th className="db-th db-th-nosort" title="Full Wikipedia description">Desc</th>
              <th className="db-th db-th-nosort" title="Source URL + reference links">Links</th>
              <th className="db-th db-th-nosort db-th-hero" title="Hero image status">H</th>
              <th className="db-th db-th-nosort db-th-img" title="Click to expand all images" onClick={() => { setAllImgsExpanded(p => !p); setExpandedImgs(new Set()) }}>IMG</th>
              <th className="db-th db-th-nosort" title="Last edited by (user or initial import)">User</th>
              <th className="db-th db-th-nosort db-th-db" title="Source database">DB</th>
              <th className="db-th" onClick={() => handleSort('audited')} title="Audit status — green check means audited">Aud{sortArrow('audited')}</th>
              <th className="db-th" onClick={() => handleSort('confidence')} title="AI confidence score (0.0–1.0)">Conf{sortArrow('confidence')}</th>
              <th className="db-th" onClick={() => handleSort('edited_at')}>Edited{sortArrow('edited_at')}</th>
              <th className="db-th db-th-nosort db-th-id" title="Site UUID — click to copy">ID</th>
              {isFounder && <th className="db-th db-th-edit">Edit</th>}
            </tr>
          </thead>
          <tbody>
            {displayedSites.map(site => {
              const period = resolvePeriod(site.pn, site.p)
              const isEditingType = editingCell?.id === site.id && editingCell.field === 'type'
              const isEditingPeriod = editingCell?.id === site.id && editingCell.field === 'period'
              const isEditingCountry = editingCell?.id === site.id && editingCell.field === 'country'
              const flagUrl = site.c ? getCountryFlatFlagUrl(site.c) : null

              const isPending = pendingEdits.has(site.id)
              const srcCfg = SOURCE_CONFIG[site.s]

              return (
                <tr key={site.id} className={`db-row ${isPending ? 'db-row-pending' : ''}`}>
                  {/* Name */}
                  <td className="db-td db-td-name">
                    <div className="db-td-flex">
                      <span className="db-name-link" onClick={() => openPopup(site)} title="Show popup">{site.n}</span>
                      <CopyButton text={site.n} title="Copy name" size={11} />
                    </div>
                  </td>

                  {/* Coordinates */}
                  <td className="db-td db-td-coords">
                    <div className="db-td-flex">
                      <span className="db-coords-link" onClick={() => viewOnGlobe(site.id)} title="View on globe">{site.la.toFixed(4)}, {site.lo.toFixed(4)}</span>
                      <CopyButton text={`${site.la.toFixed(4)}, ${site.lo.toFixed(4)}`} title="Copy coordinates" size={11} />
                    </div>
                  </td>

                  {/* Type cell */}
                  <td
                    className={`db-td db-td-editable ${isEditingType ? 'editing' : ''}`}
                    onClick={() => !isEditingType && isFounder && startInlineEdit(site, 'type')}
                  >
                    {isEditingType ? (
                      <select
                        className="db-inline-select"
                        value={editValue}
                        onChange={e => setEditValue(e.target.value)}
                        onBlur={commitInlineEdit}
                        onKeyDown={e => { if (e.key === 'Escape') cancelInlineEdit(); if (e.key === 'Enter') commitInlineEdit() }}
                        autoFocus
                      >
                        <option value="">-- none --</option>
                        {CATEGORY_OPTIONS.map(c => <option key={c} value={c}>{c}</option>)}
                      </select>
                    ) : site.t ? (
                      <MetadataBadge label={site.t} color={getCategoryColor(site.t)} size="sm" />
                    ) : (
                      <span className="db-badge missing">MISSING</span>
                    )}
                  </td>

                  {/* Period cell */}
                  <td
                    className={`db-td db-td-editable ${isEditingPeriod ? 'editing' : ''}`}
                    onClick={() => !isEditingPeriod && isFounder && startInlineEdit(site, 'period')}
                  >
                    {isEditingPeriod ? (
                      <select
                        className="db-inline-select"
                        value={editValue}
                        onChange={e => setEditValue(e.target.value)}
                        onBlur={commitInlineEdit}
                        onKeyDown={e => { if (e.key === 'Escape') cancelInlineEdit(); if (e.key === 'Enter') commitInlineEdit() }}
                        autoFocus
                      >
                        <option value="Unknown">Unknown</option>
                        {SORTED_PERIODS.filter(p => p !== 'Unknown').map(p => <option key={p} value={p}>{p}</option>)}
                      </select>
                    ) : !hasPeriodIssue(site) ? (
                      <MetadataBadge label={period} color={getPeriodColor(period)} size="sm" />
                    ) : (
                      <span className="db-badge missing">{period}</span>
                    )}
                  </td>

                  {/* Country cell */}
                  <td
                    className={`db-td db-td-country db-td-editable ${isEditingCountry ? 'editing' : ''}`}
                    onClick={() => !isEditingCountry && isFounder && startInlineEdit(site, 'country')}
                  >
                    {isEditingCountry ? (
                      <input
                        className="db-inline-input"
                        value={editValue}
                        onChange={e => setEditValue(e.target.value)}
                        onBlur={commitInlineEdit}
                        onKeyDown={e => { if (e.key === 'Escape') cancelInlineEdit(); if (e.key === 'Enter') commitInlineEdit() }}
                        autoFocus
                      />
                    ) : site.c ? (
                      <>
                        {flagUrl && <img src={flagUrl} className="db-flag" alt="" />}
                        <span>{site.c}</span>
                      </>
                    ) : (
                      <span className="db-missing">MISSING</span>
                    )}
                  </td>

                  {/* Card Description */}
                  <td className="db-td db-td-card-desc">
                    {site.cd ? (
                      expandedRows.has('cd-' + site.id) ? (
                        <span className="db-desc-full" onClick={() => toggleExpand('cd-' + site.id)}>{site.cd}</span>
                      ) : (
                        <span className="db-desc-truncated db-card-desc-text" onClick={() => toggleExpand('cd-' + site.id)}>
                          {site.cd.length > 40 ? site.cd.slice(0, 40) + '\u2026' : site.cd}
                        </span>
                      )
                    ) : <span className="db-missing">&mdash;</span>}
                  </td>

                  {/* Description */}
                  <td className="db-td db-td-desc">
                    {site.d ? (
                      expandedRows.has(site.id) ? (
                        <span className="db-desc-full" onClick={() => toggleExpand(site.id)}>{site.d}</span>
                      ) : (
                        <span className="db-desc-truncated" onClick={() => toggleExpand(site.id)}>
                          {site.d.length > 40 ? site.d.slice(0, 40) + '\u2026' : site.d}
                        </span>
                      )
                    ) : <span className="db-missing">&mdash;</span>}
                  </td>

                  {/* Links — source URL favicon + reference link favicons */}
                  <td className="db-td db-td-url">
                    {(() => {
                      const links: { url: string; domain: string; title: string }[] = []
                      if (site.u) {
                        try { links.push({ url: site.u, domain: new URL(site.u).hostname, title: site.u }) } catch { /* bad url */ }
                      }
                      if (site.rf) {
                        for (const r of site.rf) {
                          if (r.u && !links.some(l => l.domain === r.d)) {
                            links.push({ url: r.u, domain: r.d, title: r.t || r.d })
                          }
                        }
                      }
                      return links.length > 0 ? (
                        <div className="db-links-row">
                          {links.map((l, i) => (
                            <a key={i} href={l.url} target="_blank" rel="noopener noreferrer" title={l.title}>
                              <img
                                src={`https://www.google.com/s2/favicons?domain=${l.domain}&sz=16`}
                                alt={l.domain}
                                width="16"
                                height="16"
                                className="db-link-favicon"
                                loading="lazy"
                                onError={e => { (e.target as HTMLImageElement).style.display = 'none' }}
                              />
                            </a>
                          ))}
                        </div>
                      ) : <span className="db-missing">&mdash;</span>
                    })()}
                  </td>

                  {/* Hero status */}
                  <td
                    className={`db-td db-td-hero ${isFounder ? 'db-td-hero-clickable' : ''}`}
                    onClick={e => openHeroPopup(site.id, e)}
                  >
                    {heroStatus.images[site.id]
                      ? <span className="db-hero-yes" title={heroStatus.images[site.id].path}>&#10003;</span>
                      : heroStatus.complete
                        ? <span className="db-hero-no" title="No hero image">&#10007;</span>
                        : <span className="db-muted" title="Hero status unavailable">&mdash;</span>}
                  </td>

                  {/* Thumbnail image */}
                  <td
                    className="db-td db-td-img"
                    onClick={() => {
                      if (!site.i) return
                      setExpandedImgs(prev => {
                        const next = new Set(prev)
                        if (next.has(site.id)) next.delete(site.id)
                        else next.add(site.id)
                        return next
                      })
                    }}
                  >
                    {site.i ? (
                      <img
                        src={site.i}
                        alt=""
                        loading="lazy"
                        className={`db-img-thumb ${(allImgsExpanded || expandedImgs.has(site.id)) ? 'db-img-expanded' : ''}`}
                      />
                    ) : <span className="db-muted">&mdash;</span>}
                  </td>

                  {/* User (edited by) */}
                  <td className={`db-td db-td-edited db-edited-${site.eb || 'initial'}`}>
                    {site.eb || 'initial'}
                  </td>

                  {/* DB source badge */}
                  <td className="db-td db-td-db">
                    {srcCfg && (
                      <span className="db-source-abbr" style={{ background: srcCfg.color + '25', color: srcCfg.color, borderColor: srcCfg.color + '55' }}>
                        {srcCfg.abbr}
                      </span>
                    )}
                  </td>

                  {/* Audited */}
                  <td className="db-td db-td-audited" title={site.aud || ''}>
                    {site.aud
                      ? <span className="db-audited-yes" title={formatRelativeDate(site.aud)}>&#10003;</span>
                      : <span className="db-audited-no">&mdash;</span>}
                  </td>

                  {/* Confidence */}
                  <td className="db-td db-td-conf" title={site.cf != null ? `${site.cf}` : 'No score'}>
                    {site.cf != null ? (
                      <span className="db-conf-badge" style={{ background: confColor(site.cf) + '20', color: confColor(site.cf), borderColor: confColor(site.cf) + '55' }}>
                        {site.cf.toFixed(2)}
                      </span>
                    ) : <span className="db-muted">&mdash;</span>}
                  </td>

                  {/* Last edited (timestamp) — click for history */}
                  <td
                    className={`db-td db-td-timestamp ${isFounder && site.ea ? 'db-td-clickable' : ''}`}
                    title={isFounder && site.ea ? 'Click to view edit history' : ''}
                    onClick={() => site.ea && !historyLoading && fetchSiteHistory(site.id, site.n)}
                  >
                    {site.ea ? formatRelativeDate(site.ea) : <span className="db-muted">&mdash;</span>}
                  </td>

                  {/* Site ID */}
                  <td className="db-td db-td-id">
                    <div className="db-td-flex">
                      <CopyButton text={site.id} title="Copy site ID" size={11} />
                      <span className="db-id-text" title={site.id}>{site.id.slice(0, 8)}</span>
                    </div>
                  </td>

                  {/* Edit button */}
                  {isFounder && (
                    <td className="db-td db-td-edit">
                      <button className="db-edit-btn" onClick={() => openEditModal(site)} title="Edit all fields">
                        &#9998;
                      </button>
                      <button className="db-delete-btn" onClick={() => deleteSite(site)} title="Delete site">
                        &times;
                      </button>
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
        {hasMore && (
          <div className="db-load-more">
            <button onClick={() => setVisibleRows(v => v + ROWS_PER_PAGE)}>
              Load more ({filteredSites.length - visibleRows} remaining)
            </button>
          </div>
        )}
      </div>

      {/* Hero popover */}
      {heroPopup && (
        <div
          className="db-hero-popover"
          ref={heroPopoverRef}
          style={{
            top: heroPopup.rect.bottom + 4,
            left: Math.min(heroPopup.rect.left, window.innerWidth - 320),
          }}
        >
          <div className="db-hero-popover-title">Set Hero Image</div>
          <input
            className="db-hero-input"
            placeholder="Image URL"
            value={heroImageUrl}
            onChange={e => setHeroImageUrl(e.target.value)}
            autoFocus
          />
          <input
            className="db-hero-input"
            placeholder="Attribution URL"
            value={heroAttrUrl}
            onChange={e => setHeroAttrUrl(e.target.value)}
          />
          {heroError && <div className="db-hero-error">{heroError}</div>}
          <button
            className="db-hero-submit"
            onClick={handleSetHero}
            disabled={heroSaving || !heroImageUrl}
          >
            {heroSaving ? 'Saving...' : 'Set Hero'}
          </button>
        </div>
      )}

      {/* Footer */}
      <div className="db-footer">
        Showing {displayedSites.length} of {filteredSites.length} sites
        {filteredSites.length < sites.length && ` (${sites.length} total)`}
        {sourceFilter !== 'all' && ` \u2014 source: ${SOURCE_CONFIG[sourceFilter]?.name}`}
      </div>

      {/* Site Popup Overlay */}
      {popupSite && <SitePopupOverlay site={popupSite} onClose={() => setPopupSite(null)} />}

      {/* Pending changes bar */}
      {pendingEdits.size > 0 && (
        <div className="db-pending-bar">
          <span className="db-pending-count">{pendingEdits.size} pending change{pendingEdits.size !== 1 ? 's' : ''}</span>
          <button className="db-btn db-btn-discard" onClick={discardAllEdits}>Discard All</button>
          <button className="db-btn db-btn-commit" onClick={() => setShowReviewModal(true)}>
            Review &amp; Commit
          </button>
        </div>
      )}

      {/* Review modal */}
      {showReviewModal && (
        <div className="db-modal-overlay" onClick={() => !committing && setShowReviewModal(false)}>
          <div className="db-modal db-modal-review" onClick={e => e.stopPropagation()}>
            <div className="db-modal-header">
              <h2>Review Changes ({pendingEdits.size} edit{pendingEdits.size !== 1 ? 's' : ''})</h2>
              <button className="db-modal-close" onClick={() => !committing && setShowReviewModal(false)}>&times;</button>
            </div>
            <div className="db-modal-body db-review-list">
              {Array.from(pendingEdits.values()).map(edit => (
                <div key={edit.edited.id} className="db-review-item">
                  <div className="db-review-name">{edit.edited.n}</div>
                  {edit.changes.map(({ field, label, oldVal, newVal }) => (
                    <div key={field} className="db-review-change">
                      <span className="db-review-field">{label}:</span>
                      <span className="db-review-old">{oldVal || '(empty)'}</span>
                      <span className="db-review-arrow">&rarr;</span>
                      <span className="db-review-new">{newVal || '(empty)'}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
            <div className="db-modal-footer">
              <button className="db-btn db-btn-cancel" onClick={() => setShowReviewModal(false)} disabled={committing}>Cancel</button>
              <button className="db-btn db-btn-commit" onClick={commitAllEdits} disabled={committing}>
                {committing ? 'Committing...' : 'Commit All'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upload modal */}
      {showUploadModal && (
        <div className="db-modal-overlay" onClick={() => !uploading && closeUpload()}>
          <div className="db-modal db-modal-upload" onClick={e => e.stopPropagation()}>
            <div className="nerv-inner" />
            <div className="db-modal-header">
              <h2>UPLOAD SITES</h2>
              <button className="db-modal-close" onClick={closeUpload} disabled={uploading}>&times;</button>
            </div>
            <div className="db-modal-body">
              <div className="db-upload-controls">
                <div className="db-upload-target-row">
                  <span className="db-upload-target-label">Target</span>
                  <div className="db-upload-target-pills">
                    {Object.entries(SOURCE_CONFIG).map(([id, cfg]) => (
                      <button
                        key={id}
                        className={`db-source-pill ${uploadTarget === id ? 'active' : ''}`}
                        style={{
                          borderColor: uploadTarget === id ? cfg.color : undefined,
                          background: uploadTarget === id ? cfg.color + '18' : undefined,
                          color: uploadTarget === id ? cfg.color : undefined,
                        }}
                        onClick={() => !uploadFileName && setUploadTarget(id)}
                        disabled={!!uploadFileName}
                        title={uploadFileName ? 'Clear the file first to change target' : `Upload to ${cfg.name}`}
                      >
                        <span className="led" style={{ background: cfg.color, boxShadow: uploadTarget === id ? `0 0 4px ${cfg.color}` : 'none' }} />
                        {cfg.name}
                      </button>
                    ))}
                  </div>
                </div>

                {!uploadFileName && (
                  <div
                    className={`db-upload-dropzone ${uploadDragOver ? 'dragover' : ''}`}
                    onDragOver={e => { e.preventDefault(); setUploadDragOver(true) }}
                    onDragLeave={() => setUploadDragOver(false)}
                    onDrop={handleUploadDrop}
                    onClick={() => document.getElementById('upload-file-input')?.click()}
                  >
                    <div className="db-dropzone-inner" />
                    <input id="upload-file-input" type="file" accept=".csv,.json,.geojson" onChange={handleUploadFile} style={{ display: 'none' }} />
                    <div className="db-dropzone-icon">+</div>
                    <div className="db-dropzone-text">Drop file here or click to browse</div>
                    <div className="db-dropzone-hint">CSV, JSON, or GeoJSON</div>
                  </div>
                )}
              </div>

              {uploadParsed.length > 0 && (
                <>
                  {/* NV status block summary */}
                  <div className="db-upload-summary">
                    <span className="db-upload-file">{uploadFileName}</span>
                    <div className="db-upload-stats-grid">
                      <span className="db-upload-nv-block nv-ok">
                        <span className="db-upload-nv-count digit-roll">{uploadParsed.filter(p => p._status === 'update' && (!p._changedFields || p._changedFields.length === 0)).length}</span>
                        <span className="db-upload-nv-label">UNCHANGED</span>
                      </span>
                      <span className="db-upload-nv-block nv-warn">
                        <span className="db-upload-nv-count digit-roll">{uploadParsed.filter(p => p._status === 'update' && p._changedFields && p._changedFields.length > 0).length}</span>
                        <span className="db-upload-nv-label">CHANGED</span>
                      </span>
                      <span className="db-upload-nv-block nv-new">
                        <span className="db-upload-nv-count digit-roll">{uploadParsed.filter(p => p._status === 'insert').length}</span>
                        <span className="db-upload-nv-label">NEW</span>
                      </span>
                      {uploadParsed.filter(p => p._status === 'error').length > 0 && (
                        <span className="db-upload-nv-block nv-fail">
                          <span className="db-upload-nv-count digit-roll">{uploadParsed.filter(p => p._status === 'error').length}</span>
                          <span className="db-upload-nv-label">ERRORS</span>
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Per-field change breakdown — NERV badges */}
                  {(() => {
                    const fieldCounts: Record<string, number> = {}
                    for (const p of uploadParsed) {
                      if (p._changedFields) {
                        for (const f of p._changedFields) {
                          fieldCounts[f] = (fieldCounts[f] || 0) + 1
                        }
                      }
                    }
                    const newCount = uploadParsed.filter(p => p._status === 'insert').length
                    const entries = Object.entries(fieldCounts).sort((a, b) => b[1] - a[1])
                    if (entries.length === 0 && newCount === 0) return null
                    return (
                      <div className="db-upload-field-breakdown">
                        {entries.map(([field, count]) => (
                          <span
                            key={field}
                            className={`db-field-badge ${uploadFieldFilter === field ? 'db-field-active' : ''}`}
                            onClick={() => setUploadFieldFilter(prev => prev === field ? null : field)}
                          >
                            <span className="db-field-change-count">{count}</span>
                            {field.replace(/_/g, ' ')}
                          </span>
                        ))}
                        {newCount > 0 && (
                          <span
                            className={`db-field-badge db-field-badge-new ${uploadFieldFilter === '_new' ? 'db-field-active' : ''}`}
                            onClick={() => setUploadFieldFilter(prev => prev === '_new' ? null : '_new')}
                          >
                            <span className="db-field-change-count">{newCount}</span>
                            new sites
                          </span>
                        )}
                      </div>
                    )
                  })()}

                  {/* Diff view — mini NERV panels */}
                  <div className="db-upload-diff">
                    {uploadParsed
                      .filter(p => {
                        if (uploadFieldFilter === '_new') return p._status === 'insert'
                        if (uploadFieldFilter) return p._status === 'update' && p._changedFields?.includes(uploadFieldFilter)
                        return p._status === 'error' || hasUploadChanges(p)
                      })
                      .slice(0, 100)
                      .map((p, i) => (
                        <div key={i} className={`db-diff-item db-diff-${p._status}`}>
                          <div className="db-diff-header">
                            <span className={`db-upload-status-pill db-upload-status-${p._status}`}>
                              {p._status === 'error' ? 'ERROR' : p._status === 'insert' ? 'NEW' : 'CAUTION'}
                            </span>
                            <span className="db-diff-name">{p.name}</span>
                            {p._status === 'error' && <span>{p._error}</span>}
                            {p._changedFields && (
                              <span className="db-diff-count">{p._changedFields.length} field{p._changedFields.length !== 1 ? 's' : ''}</span>
                            )}
                          </div>
                          {p._status === 'update' && p._changedFields && p._currentData && (
                            <div className="db-diff-fields">
                              {(uploadFieldFilter && uploadFieldFilter !== '_new' ? p._changedFields.filter(f => f === uploadFieldFilter) : p._changedFields).map(field => {
                                const label = field.replace(/_/g, ' ')
                                if (field === 'description_citations') {
                                  const count = p.description_citations?.length ?? 0
                                  return (
                                    <div key={field} className="db-diff-row">
                                      <span className="db-diff-field">{label}</span>
                                      <span className="db-diff-new">{count} citation{count !== 1 ? 's' : ''}</span>
                                    </div>
                                  )
                                }
                                if (field === 'reference_links') {
                                  const refs = p.reference_links ?? []
                                  return (
                                    <div key={field} className="db-diff-row">
                                      <span className="db-diff-field">{label}</span>
                                      <span className="db-diff-new">
                                        {refs.length} link{refs.length !== 1 ? 's' : ''}
                                        {refs.length > 0 && <span style={{ opacity: 0.6, marginLeft: 6 }}>({refs.map(r => r.domain).join(', ')})</span>}
                                      </span>
                                    </div>
                                  )
                                }
                                const oldVal = String((p._currentData as Record<string, unknown>)?.[field] ?? '')
                                const newVal = String((p as unknown as Record<string, unknown>)[field] ?? '')
                                return (
                                  <div key={field} className="db-diff-row">
                                    <span className="db-diff-field">{label}</span>
                                    <span className="db-diff-old">{oldVal || '(empty)'}</span>
                                    <span className="db-diff-arrow">&rarr;</span>
                                    <span className="db-diff-new">{newVal || '(empty)'}</span>
                                  </div>
                                )
                              })}
                            </div>
                          )}
                          {p._status === 'insert' && (
                            <div className="db-diff-fields">
                              <div className="db-diff-row"><span className="db-diff-field">type</span><span className="db-diff-new">{p.site_type || '(none)'}</span></div>
                              <div className="db-diff-row"><span className="db-diff-field">period</span><span className="db-diff-new">{p.period_name || '(none)'}</span></div>
                              <div className="db-diff-row"><span className="db-diff-field">country</span><span className="db-diff-new">{p.country || '(none)'}</span></div>
                            </div>
                          )}
                        </div>
                      ))}
                    {!uploadParsed.some(p => p._status === 'error' || hasUploadChanges(p)) && (
                      <div className="db-diff-empty">No changes detected &mdash; all uploaded sites match the {showsLiveDatabase ? 'current database' : 'version on screen'}.</div>
                    )}
                  </div>
                </>
              )}
            </div>
            {uploading && (
              <div className={`db-upload-progress ${
                uploadProgress.phase.includes('snapshot') || uploadProgress.phase.includes('Snapshot') ? 'phase-snapshot' :
                uploadProgress.phase.includes('Rebuilding') || uploadProgress.phase.includes('audited') ? 'phase-rebuild' :
                ''
              }`}>
                <div className="db-upload-progress-phase">
                  <span className={`db-upload-status-pill ${
                    uploadProgress.phase.includes('snapshot') || uploadProgress.phase.includes('Snapshot') ? 'db-upload-status-update' :
                    uploadProgress.phase.includes('Rebuilding') ? 'db-upload-status-update' :
                    'db-upload-status-insert'
                  }`}>
                    {uploadProgress.phase.includes('snapshot') || uploadProgress.phase.includes('Snapshot') ? 'SNAPSHOT' :
                     uploadProgress.phase.includes('Rebuilding') ? 'REBUILD' :
                     uploadProgress.phase.includes('audited') ? 'AUDIT' :
                     'UPLOAD'}
                  </span>
                </div>
                <div className="db-upload-progress-bar-track">
                  <div
                    className="db-upload-progress-bar-fill"
                    style={{ width: uploadProgress.total > 0 ? `${(uploadProgress.sent / uploadProgress.total) * 100}%` : '0%' }}
                  />
                </div>
                <div className="db-upload-progress-text">
                  <span className="digit-roll" key={uploadProgress.sent}>{uploadProgress.sent}</span>
                  {' / '}
                  {uploadProgress.total}
                </div>
                <div className="db-upload-progress-sub">
                  {uploadProgress.phase}
                </div>
                {uploadProgress.total > 0 && (
                  <div className="db-upload-progress-chunks">
                    {Array.from({ length: Math.ceil(uploadProgress.total / CHUNK_SIZE) }, (_, i) => {
                      const chunkEnd = Math.min((i + 1) * CHUNK_SIZE, uploadProgress.total)
                      const isDone = uploadProgress.sent >= chunkEnd
                      const isActive = uploadProgress.sent >= i * CHUNK_SIZE && uploadProgress.sent < chunkEnd
                      return <div key={i} className={`db-upload-chunk ${isDone ? 'done' : isActive ? 'active' : ''}`} />
                    })}
                  </div>
                )}
              </div>
            )}
            <div className="db-modal-footer">
              <div className="db-modal-footer-toggles">
                <button
                  className={`db-upload-audited-toggle ${uploadCreateSnapshot ? 'active' : ''}`}
                  onClick={() => setUploadCreateSnapshot(!uploadCreateSnapshot)}
                  title="Create a snapshot of the current database state before applying changes. This allows you to roll back."
                >
                  <span className={`db-toggle-led ${uploadCreateSnapshot ? 'on' : 'off'}`} />
                  Create snapshot
                </button>
                <button
                  className={`db-upload-audited-toggle ${uploadMarkAudited ? 'active' : ''} ${!uploadMarkAudited && uploadParsed.length > 0 ? 'db-audited-remind' : ''}`}
                  onClick={() => setUploadMarkAudited(!uploadMarkAudited)}
                  title="Mark all sites in this source as audited after upload. Enable this if you've reviewed the full database, not just the uploaded sites."
                >
                  <span className={`db-toggle-led ${uploadMarkAudited ? 'on' : 'off'}`} />
                  Mark all as audited
                </button>
              </div>
              <div className="db-modal-footer-buttons">
                <button className="db-btn db-btn-cancel" onClick={closeUpload} disabled={uploading}>Cancel</button>
                <button className={`db-btn ${uploadCreateSnapshot ? 'db-btn-commit' : 'db-btn-warn'}`} onClick={commitUpload} disabled={uploading || uploadParsed.filter(p => p._status !== 'error').length === 0} title={uploadCreateSnapshot ? 'Creates a snapshot of current state, then applies all changes' : 'No snapshot — changes cannot be rolled back!'}>
                  <span>{uploading ? 'Applying...' : uploadCreateSnapshot ? 'Snapshot & Apply' : 'Apply Without Snapshot'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Undo Preview Modal */}
      {snapshotPreview && (
        <div className="db-modal-overlay" onClick={() => !snapshotPreviewLoading && setSnapshotPreview(null)}>
          <div className="db-modal db-modal-upload" onClick={e => e.stopPropagation()}>
            <div className="nerv-inner" />
            <div className="db-modal-header">
              <h2>UNDO PREVIEW</h2>
              {snapshotPreview.source_id && (
                <span className="db-snapshot-source-badge" style={{ borderColor: SOURCE_CONFIG[snapshotPreview.source_id]?.color, background: SOURCE_CONFIG[snapshotPreview.source_id]?.color + '15' }}>
                  <span className="db-snapshot-source-dot" style={{ background: SOURCE_CONFIG[snapshotPreview.source_id]?.color }} />
                  {SOURCE_CONFIG[snapshotPreview.source_id]?.name || snapshotPreview.source_id}
                </span>
              )}
              <button className="db-modal-close" onClick={() => setSnapshotPreview(null)} disabled={snapshotPreviewLoading}>&times;</button>
            </div>
            <div className="db-modal-body">
              <div className="db-upload-summary">
                <span className="db-upload-file">{snapshotPreview.description}</span>
                <span className="db-upload-stat db-upload-unchanged">{snapshotPreview.unchanged_count} unchanged</span>
                <span className="db-upload-stat db-upload-update">{snapshotPreview.changed_count} changed</span>
                {snapshotPreview.deleted_count > 0 && (
                  <span className="db-upload-stat db-upload-error">{snapshotPreview.deleted_count} deleted since</span>
                )}
                {!!removeCount && (
                  <span className="db-upload-stat db-upload-error">{removeCount} to delete</span>
                )}
                <span className="db-snapshot-preview-meta">{snapshotPreview.created_by || '—'} &middot; {formatRelativeDate(snapshotPreview.created_at)}</span>
              </div>

              <div className="db-upload-diff">
                {snapshotPreview.remove_sites?.map(site => (
                  <div key={site.site_id} className="db-diff-item db-diff-delete">
                    <div className="db-diff-header">
                      <span className="db-upload-status-pill db-upload-status-error">DELETE</span>
                      <span className="db-diff-name" title={site.site_id}>{site.name || site.site_id}</span>
                    </div>
                  </div>
                ))}
                {snapshotPreview.sites
                  .filter(s => s.status === 'changed' || s.status === 'deleted')
                  .map(s => (
                    <div key={s.site_id} className={`db-diff-item ${s.status === 'deleted' ? 'db-diff-insert' : 'db-diff-update'}`}>
                      <div className="db-diff-header">
                        <span className={`db-upload-status-pill ${s.status === 'deleted' ? 'db-upload-status-error' : 'db-upload-status-update'}`}>
                          {s.status === 'deleted' ? 'RECREATE' : 'REVERT'}
                        </span>
                        <span className="db-diff-name">{s.name}</span>
                        {s.fields.length > 0 && (
                          <span className="db-diff-count">{s.fields.length} field{s.fields.length !== 1 ? 's' : ''}</span>
                        )}
                      </div>
                      {s.status === 'changed' && s.fields.length > 0 && (
                        <div className="db-diff-fields">
                          {s.fields.map(f => (
                            <div key={f.field} className="db-diff-row">
                              <span className="db-diff-field">{f.field.replace(/_/g, ' ')}</span>
                              <span className="db-diff-old">{f.current || '(empty)'}</span>
                              <span className="db-diff-arrow">&rarr;</span>
                              <span className="db-diff-new">{f.restore_to || '(empty)'}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                {restoreCount === 0 && !removeCount && (
                  <div className="db-diff-empty">No changes found among the sites in this checkpoint.</div>
                )}
              </div>
            </div>
            <div className="db-modal-footer">
              <div className="db-upload-snapshot-notice">
                Restoring reverts changed sites and recreates deleted sites.{' '}
                {pendingEdits.size > 0 && (
                  <strong>Restoring discards {pendingEdits.size} pending edit{pendingEdits.size === 1 ? '' : 's'}. </strong>
                )}
                {!!removeCount && <strong>This will delete the sites marked DELETE. </strong>}
                {removeCount === undefined && snapshotPreview.snapshot_type === 'manual' && (
                  <strong>It also deletes sites added since this checkpoint in {snapshotPreview.source_id || 'all curated sources'}. Those deletions are not listed above. </strong>
                )}
                {snapshotPreview.snapshot_type === 'undo'
                  ? 'No new undo checkpoint will be created.'
                  : 'A new undo checkpoint is created automatically.'}
                {snapshotPreview.deleted_count > 0 && snapshotPreview.snapshot_type !== 'undo' && (
                  <strong> Undo will keep recreated sites.</strong>
                )}
              </div>
              <div className="db-modal-footer-buttons">
                <button className="db-btn db-btn-cancel" onClick={() => setSnapshotPreview(null)} disabled={snapshotPreviewLoading}>Close</button>
                <button className="db-btn db-btn-restore" onClick={() => restoreDbSnapshot(snapshotPreview.snapshot_id)} disabled={snapshotPreviewLoading || (!restoreCount && !removeCount)}>
                  {(!removeCount || !!restoreCount) && `Restore ${restoreCount} site${restoreCount !== 1 ? 's' : ''}`}
                  {!!removeCount && `${restoreCount ? ' and delete' : 'Delete'} ${removeCount} site${removeCount !== 1 ? 's' : ''}`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Site Edit History Modal */}
      {historyModal && (
        <div className="db-modal-overlay" onClick={() => setHistoryModal(null)}>
          <div className="db-modal db-modal-upload" onClick={e => e.stopPropagation()}>
            <div className="nerv-inner" />
            <div className="db-modal-header">
              <h2>{historyLoading ? 'LOADING...' : 'EDIT HISTORY'} &mdash; {historyModal.siteName}</h2>
              <button className="db-modal-close" onClick={() => setHistoryModal(null)}>&times;</button>
            </div>
            <div className="db-modal-body">
              {historyModal.history.length === 0 ? (
                <div className="db-diff-empty">No edit history found for this site.</div>
              ) : (
                <div className="db-upload-diff">
                  {historyModal.history.map((entry, i) => {
                    const dt = new Date(entry.date)
                    const dateStr = dt.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
                    const timeStr = dt.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
                    return (
                      <div key={i} className="db-diff-item db-diff-update">
                        <div className="db-diff-header">
                          <SnapshotType type={entry.type} />
                          <span className="db-diff-name">{dateStr} {timeStr}</span>
                          <span className="db-diff-count">{entry.by || '—'} &middot; {entry.changes.length} field{entry.changes.length !== 1 ? 's' : ''}</span>
                        </div>
                        {entry.changes.length > 0 ? (
                          <div className="db-diff-fields">
                            {entry.changes.map(c => (
                              <div key={c.field} className="db-diff-row">
                                <span className="db-diff-field">{c.field.replace(/_/g, ' ')}</span>
                                <span className="db-diff-old">{c.before || '(empty)'}</span>
                                <span className="db-diff-arrow">&rarr;</span>
                                <span className="db-diff-new">{c.after || '(empty)'}</span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="db-diff-fields">
                            <span className="db-diff-count" style={{ padding: '4px 0' }}>{entry.description}</span>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
            <div className="db-modal-footer">
              <button className="db-btn db-btn-cancel" onClick={() => setHistoryModal(null)}>Close</button>
            </div>
          </div>
        </div>
      )}

      {/* Diff Modal */}
      {showDiffModal && (
        <div className="db-modal-overlay" onClick={() => !diffLoading && setShowDiffModal(false)}>
          <div className="db-modal db-diff-modal" onClick={e => e.stopPropagation()}>
            <div className="db-modal-header">
              <h2>Snapshot Diff</h2>
              <button className="db-modal-close" onClick={() => setShowDiffModal(false)}>&times;</button>
            </div>
            <div className="db-modal-body db-diff-body">
              {/* Selector row */}
              <div className="db-diff-selectors">
                <div className="db-diff-select-group">
                  <label>From</label>
                  <select value={diffFrom} onChange={e => setDiffFrom(e.target.value)}>
                    {snapshots.map(s => (
                      <option key={s.date} value={s.date}>
                        {s.date} ({s.sites.toLocaleString()} sites)
                      </option>
                    ))}
                  </select>
                </div>
                <span className="db-diff-arrow">&rarr;</span>
                <div className="db-diff-select-group">
                  <label>To</label>
                  <select value={diffTo} onChange={e => setDiffTo(e.target.value)}>
                    {snapshots.map(s => (
                      <option key={s.date} value={s.date}>
                        {s.date} ({s.sites.toLocaleString()} sites)
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  className="db-btn db-btn-save"
                  onClick={fetchDiff}
                  disabled={diffLoading || diffFrom === diffTo}
                >
                  {diffLoading ? 'Loading...' : 'Compare'}
                </button>
              </div>

              {diffError && <div className="db-diff-error">{diffError}</div>}

              {diffData && (
                <>
                  {/* Header summary */}
                  <div className="db-diff-header">
                    <span>{diffData.from_count.toLocaleString()} sites</span>
                    <span className="db-diff-arrow">&rarr;</span>
                    <span>{diffData.to_count.toLocaleString()} sites</span>
                  </div>

                  {/* Summary pills */}
                  <div className="db-diff-summary">
                    <span className="db-diff-pill db-diff-pill-added">+{diffData.summary.added} added</span>
                    <span className="db-diff-pill db-diff-pill-removed">&minus;{diffData.summary.removed} removed</span>
                    <span className="db-diff-pill db-diff-pill-changed">~{diffData.summary.changed} changed</span>
                  </div>

                  {/* Field breakdown */}
                  {Object.keys(diffData.summary.fields).length > 0 && (
                    <div className="db-diff-fields-bar">
                      {Object.entries(diffData.summary.fields)
                        .sort(([, a], [, b]) => b - a)
                        .map(([field, count]) => (
                          <span key={field} className="db-diff-field-tag">{field}: {count}</span>
                        ))}
                    </div>
                  )}

                  {/* Changed section */}
                  {diffData.changed.length > 0 && (
                    <div className="db-diff-section">
                      <div className="db-diff-section-header db-diff-section-changed" onClick={() => setDiffChangedOpen(v => !v)} style={{ cursor: 'pointer' }}>
                        <span>{diffChangedOpen ? '\u25BC' : '\u25B6'} CHANGED ({diffData.changed.length})</span>
                      </div>
                      {diffChangedOpen && <div className="db-diff-section-body">
                        {diffData.changed.map(site => {
                          const isExpanded = expandedDiffRows.has(site.id)
                          return (
                            <div key={site.id} className={`db-diff-row ${isExpanded ? 'db-diff-row-expanded' : ''}`}>
                              <div className="db-diff-row-header" onClick={() => toggleDiffRow(site.id)}>
                                <span className="db-diff-row-arrow">{isExpanded ? '\u25BC' : '\u25B6'}</span>
                                <span className="db-diff-row-name">{site.n}</span>
                                <span className="db-diff-row-fields">
                                  {Object.keys(site.fields).join(', ')}
                                </span>
                              </div>
                              {isExpanded && (
                                <div className="db-diff-row-details">
                                  <table className="db-diff-field-table">
                                    <thead>
                                      <tr>
                                        <th>Field</th>
                                        <th>Old</th>
                                        <th>New</th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {Object.entries(site.fields).map(([field, change]) => (
                                        <tr key={field}>
                                          <td className="db-diff-field-name">{field}</td>
                                          <td className="db-diff-old">{change.from || '(empty)'}</td>
                                          <td className="db-diff-new">{change.to || '(empty)'}</td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                </div>
                              )}
                            </div>
                          )
                        })}
                      </div>}
                    </div>
                  )}

                  {/* Added section */}
                  {diffData.added.length > 0 && (
                    <div className="db-diff-section">
                      <div className="db-diff-section-header db-diff-section-added" onClick={() => setDiffAddedOpen(v => !v)} style={{ cursor: 'pointer' }}>
                        <span>{diffAddedOpen ? '\u25BC' : '\u25B6'} ADDED ({diffData.added.length})</span>
                      </div>
                      {diffAddedOpen && <div className="db-diff-section-body">
                        <table className="db-diff-list-table">
                          <thead>
                            <tr>
                              <th>Name</th><th>Category</th><th>Period</th><th>Country</th>
                            </tr>
                          </thead>
                          <tbody>
                            {diffData.added.map(site => (
                              <tr key={site.id} className="db-diff-added-row">
                                <td>{site.n}</td>
                                <td>{site.t || ''}</td>
                                <td>{site.pn || ''}</td>
                                <td>{site.c || ''}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>}
                    </div>
                  )}

                  {/* Removed section */}
                  {diffData.removed.length > 0 && (
                    <div className="db-diff-section">
                      <div className="db-diff-section-header db-diff-section-removed" onClick={() => setDiffRemovedOpen(v => !v)} style={{ cursor: 'pointer' }}>
                        <span>{diffRemovedOpen ? '\u25BC' : '\u25B6'} REMOVED ({diffData.removed.length})</span>
                      </div>
                      {diffRemovedOpen && <div className="db-diff-section-body">
                        <table className="db-diff-list-table">
                          <thead>
                            <tr>
                              <th>Name</th><th>Category</th><th>Period</th><th>Country</th>
                            </tr>
                          </thead>
                          <tbody>
                            {diffData.removed.map(site => (
                              <tr key={site.id} className="db-diff-removed-row">
                                <td>{site.n}</td>
                                <td>{site.t || ''}</td>
                                <td>{site.pn || ''}</td>
                                <td>{site.c || ''}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>}
                    </div>
                  )}

                  {/* Empty state */}
                  {diffData.summary.added === 0 && diffData.summary.removed === 0 && diffData.summary.changed === 0 && (
                    <div className="db-diff-empty">No differences found between these snapshots.</div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Edit Modal */}
      {editModalSite && (
        <div className="db-modal-overlay" onClick={() => setEditModalSite(null)}>
          <div className="db-modal" onClick={e => e.stopPropagation()}>
            <div className="db-modal-header">
              <h2>Edit Site</h2>
              <button className="db-modal-close" onClick={() => setEditModalSite(null)}>&times;</button>
            </div>
            <div className="db-modal-body">
              <SiteForm
                key={editModalSite.id}
                initialValues={{
                  name: editModalSite.n,
                  description: editModalSite.d || '',
                  country: editModalSite.c || '',
                  lat: editModalSite.la,
                  lon: editModalSite.lo,
                  category: editModalSite.t || '',
                  period: resolvePeriod(editModalSite.pn, editModalSite.p),
                  sourceUrl: editModalSite.u || '',
                }}
                onChange={setModalFormValues}
                showPeriod={true}
              />
            </div>
            <div className="db-modal-footer">
              <button className="db-btn db-btn-cancel" onClick={() => setEditModalSite(null)}>Cancel</button>
              <button className="db-btn db-btn-save" onClick={saveModal} disabled={!modalFormValues?.validCoords}>Save</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
