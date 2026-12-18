import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import { config } from '../config'
import { formatCoord, timeAgo } from '../utils/formatters'
import { SiteBadges, CountryFlag, CopyButton } from '../components/metadata'
import { SOURCE_CONFIG } from '../constants/colors'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import PageHeader from '../components/layout/PageHeader'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import { useAuth } from '../contexts/AuthContext'
import LazyImage from '../components/LazyImage'
import type { SiteData } from '../data/sites'
import { ApproveModal, MergeModal } from '../components/RadarReviewModals'
import RadarDiscover, { RadarSources, type Evidence } from './RadarDiscover'
import RadarSourceReview, { type ReviewedSource } from './RadarSourceReview'
import './LyraRadarPage.css'

const LyraProfileModal = lazy(() => import('../components/LyraProfileModal'))
const ProposalsReview = lazy(() => import('../components/ProposalsReview'))

interface ExternalSource {
  source_id: string
  site_id: string
  name: string
  source_url: string | null
}

interface RadarItem {
  id: string
  review_version: string
  source_review_eligible?: boolean
  reviewed_sources?: ReviewedSource[]
  location_hold?: boolean
  site_id?: string | null
  location_conflict?: boolean
  submission_source?: string | null
  display_name: string
  original_name: string | null
  enrichment_status: string
  enrichment_score: number | null
  rejection_reason: string | null
  country: string | null
  site_type: string | null
  period_name: string | null
  period_start: number | null
  period_end: number | null
  thumbnail_url: string | null
  screenshot_url: string | null
  wikipedia_url: string | null
  lat: number | null
  lon: number | null
  description: string | null
  wikidata_id: string | null
  mention_count: number
  facts: string[]
  evidence: Evidence[]
  unique_videos: number
  unique_channels: number
  last_mentioned: string | null
  external_sources: ExternalSource[]
  confidence: string | null
  data_sources: string[]
  commons_url: string | null
  nearby_an_site: { site_id: string; name: string; distance_km: number } | null
  source: string | null
  avg_significance: number | null
  top_news_category: string | null
  is_speculative: boolean
  speculative_tag: string | null
  ai_reasoning: string | null
}

interface RadarResponse {
  items: RadarItem[]
  total_count: number
  page: number
  page_size: number
  has_more: boolean
}

/** Narrowest a review card may get. Drives both the column count and the CSS
 *  min-width, so the two can never disagree (they did: the grid divided by 300
 *  while nothing stopped a column from rendering at 34px). */
const MIN_COLUMN_PX = 320

function StatusPill({ status }: { status: string }) {
  let label: string
  let cls: string
  let hint: string
  switch (status) {
    case 'promoted':
      label = 'Added'
      cls = 'lyra-status-added'
      hint = 'Promoted to the main sites database'
      break
    case 'enriched':
      label = 'Enriched'
      cls = 'lyra-status-enriched'
      hint = 'Enriched with Wikipedia/Wikidata metadata'
      break
    case 'rejected':
      label = 'Rejected'
      cls = 'lyra-status-rejected'
      hint = 'Rejected — does not meet quality criteria'
      break
    case 'dismissed':
      label = 'Dismissed'
      cls = 'lyra-status-rejected'
      hint = 'Dismissed by founder review'
      break
    case 'matched':
      label = 'Matched'
      cls = 'lyra-status-added'
      hint = 'Merged into an existing database site'
      break
    default:
      label = 'Processing'
      cls = 'lyra-status-pending'
      hint = 'Waiting for enrichment'
  }
  return <span className={`lyra-status-pill ${cls}`} title={hint}>{label}</span>
}


const DATA_SOURCE_LABELS: Record<string, { abbr: string; title: string }> = {
  wikidata: { abbr: 'W', title: 'Wikidata' },
  wikipedia: { abbr: 'WP', title: 'Wikipedia' },
  ai_research: { abbr: 'AI', title: 'AI Research' },
  db_match: { abbr: 'DB', title: 'Database Match' },
}

const SCORE_WEIGHTS = [
  { key: 'name', label: 'Name', points: 25, check: () => true },
  { key: 'coords', label: 'Coords', points: 20, check: (d: RadarItem) => d.lat != null && d.lon != null },
  { key: 'country', label: 'Country', points: 10, check: (d: RadarItem) => !!d.country },
  { key: 'category', label: 'Category', points: 10, check: (d: RadarItem) => !!d.site_type },
  { key: 'period', label: 'Period', points: 10, check: (d: RadarItem) => !!d.period_name },
  { key: 'desc', label: 'Desc', points: 10, check: (d: RadarItem) => !!d.description && d.description.length >= 50 },
  { key: 'wiki', label: 'Wiki URL', points: 5, check: (d: RadarItem) => !!d.wikipedia_url },
  { key: 'thumb', label: 'Thumb', points: 5, check: (d: RadarItem) => !!d.thumbnail_url },
  { key: 'wikidata', label: 'Wikidata', points: 5, check: (d: RadarItem) => !!d.wikidata_id },
] as const

function scoreColor(pct: number): string {
  // Power curve so 75% = yellow, 85% = yellow-green, 95%+ = green
  const hue = Math.round(Math.pow(pct / 100, 2.5) * 120)
  return `hsl(${hue}, 72%, 55%)`
}

const CATEGORY_GROUPS: Record<string, string> = {
  excavation: 'fieldwork', survey: 'fieldwork', underwater: 'fieldwork',
  artifact: 'analysis', dating: 'analysis', bioarchaeology: 'analysis', epigraphy: 'analysis',
  remote_sensing: 'tech', technology: 'tech', archaeoastronomy: 'tech',
  conservation: 'heritage', heritage: 'heritage', art: 'heritage', architecture: 'heritage',
  theory: 'other', general: 'other', speculative: 'other',
}

function getCategoryGroup(category: string): string {
  return CATEGORY_GROUPS[category] || 'other'
}

function ScoreBreakdown({ item }: { item: RadarItem }) {
  // The percentage comes from the API (_score_sql in api/routes/radar.py), the
  // same number the list was sorted by. SCORE_WEIGHTS only labels the chips —
  // recomputing the total here is how the two drifted apart on 167 cards.
  const pct = item.enrichment_score

  return (
    <div className="lyra-score-section">
      <div className="lyra-score-header" title={pct == null ? undefined : `Data completeness: ${pct}/100 points. Higher scores mean more metadata (coordinates, period, category, description, images) was found for this site.`}>
        {pct != null && <span className="lyra-discovery-percentage" style={{ color: scoreColor(pct) }}>{pct}%</span>}
        <span className="lyra-score-badges">
          {item.source === 'user' && item.enrichment_status === 'enriched'
            ? <span className="lyra-status-pill lyra-status-pending">Awaiting review</span>
            : <StatusPill status={item.enrichment_status} />}
          {item.confidence && (
            <div className="radar-confidence-wrapper">
              <span className={`lyra-status-pill lyra-confidence-${item.confidence}`} title={`AI confidence: ${item.confidence}`}>
                {item.confidence}
              </span>
              {item.ai_reasoning && (
                <div className="radar-ai-tooltip">{item.ai_reasoning}</div>
              )}
            </div>
          )}
          {item.mention_count > 1 && (
            <span className="lyra-discovery-mentions" title={`Mentioned in ${item.mention_count} news items`}>
              {item.mention_count}x
            </span>
          )}
        </span>
      </div>
      {pct != null && (
        <div className="lyra-score-breakdown">
          {SCORE_WEIGHTS.map(w => {
            const filled = w.check(item)
            return (
              <div key={w.key} className={`lyra-score-bar ${filled ? 'lyra-score-bar-filled' : ''}`}>
                <span className="lyra-score-label">{w.label}</span>
                <span className="lyra-score-points">{w.points}</span>
              </div>
            )
          })}
        </div>
      )}
      <div className="lyra-score-sources">
        <span className="lyra-score-sources-label">Sources:</span>
        {item.data_sources.length > 0 ? (
          item.data_sources.map(src => {
            const info = DATA_SOURCE_LABELS[src]
            if (!info) return null
            return <span key={src} className="lyra-source-tag" title={info.title}>{info.abbr}</span>
          })
        ) : (
          <span className="lyra-source-empty">&mdash;</span>
        )}
      </div>
      {item.avg_significance != null && (
        <div className="radar-significance">
          <span>Story importance</span>
          <div className="radar-significance-bar">
            <div className="radar-significance-fill"
                 style={{ width: `${(item.avg_significance / 10) * 100}%` }} />
          </div>
          <span>{item.avg_significance}/10</span>
        </div>
      )}
    </div>
  )
}

function radarItemToSiteData(item: RadarItem): SiteData {
  return {
    id: item.id,
    title: item.display_name || 'Unknown Site',
    coordinates: [item.lon ?? NaN, item.lat ?? NaN],
    category: item.site_type || 'Unknown',
    period: item.period_name || 'Unknown',
    periodStart: item.period_start,
    location: item.country || '',
    description: item.description || '',
    sourceId: 'lyra',
    sourceUrl: item.wikipedia_url || undefined,
  }
}

function DbSourceBadge({ source }: { source: string | null }) {
  const key = source === 'user' ? 'ancient_nerds_community' : 'lyra'
  const cfg = SOURCE_CONFIG[key]
  if (!cfg) return null
  return (
    <span
      className="lyra-db-badge"
      style={{ background: cfg.color + '25', color: cfg.color, borderColor: cfg.color + '55' }}
    >
      {cfg.abbr}
    </span>
  )
}

function RadarCard({ item, onViewSite, onApprove, onDismiss, onMerge, onSaveSources, priority = false }: {
  item: RadarItem
  /** A card of the first row: its thumbnail is on screen at load and is the
   *  page's largest paint, so it loads at once and ahead of the rest. */
  priority?: boolean
  onViewSite?: (site: SiteData) => void
  onApprove?: (id: string, overrides: Record<string, unknown>) => Promise<string | null>
  onDismiss?: (id: string) => void
  onSaveSources?: (sources: ReviewedSource[]) => Promise<string | null>
  onMerge?: (id: string, siteId: string) => Promise<string | null>
}) {
  const [sourcesExpanded, setSourcesExpanded] = useState(false)
  const [showApprove, setShowApprove] = useState(false)
  const [showMerge, setShowMerge] = useState(false)
  const [confirmDismiss, setConfirmDismiss] = useState(false)

  return (
    <div className="lyra-discovery-card">
      {/* Last seen — lower right corner */}
      {item.last_mentioned && (
        <span className="lyra-last-seen-corner" title={`Last mentioned ${new Date(item.last_mentioned).toLocaleString()}`}>{timeAgo(item.last_mentioned)}</span>
      )}

      {/* 1. Name — full width */}
      <div className="lyra-discovery-name-block">
        {item.location_conflict && <span className="rd-warning">Location disputed</span>}
        <h3 className="lyra-discovery-name">
          {item.display_name}
          <CopyButton text={item.display_name} title="Copy site name" size={14} />
          <DbSourceBadge source={item.source} />
        </h3>
        {item.original_name && (
          <span className="lyra-discovery-original-name">
            Corrected from "{item.original_name}"
          </span>
        )}
        {item.submission_source && /^https?:\/\//i.test(item.submission_source) && (
          <a href={item.submission_source} target="_blank" rel="noopener noreferrer">Submitted source</a>
        )}
      </div>

      {item.is_speculative && item.speculative_tag && (
        <span className="radar-speculative-badge">
          &#9888; Speculative: {item.speculative_tag.replace(/_/g, ' ')}
        </span>
      )}

      {/* Rejection reason */}
      {item.rejection_reason && (
        <div className="lyra-discovery-rejection">
          {item.rejection_reason}
        </div>
      )}

      {/* Nearby AN site proximity warning */}
      {item.nearby_an_site && (
        <div className="lyra-discovery-nearby-an">
          Near AN site: {item.nearby_an_site.name} ({item.nearby_an_site.distance_km} km)
        </div>
      )}

      {/* 3. Country + coordinates row */}
      {(item.country || (item.lat != null && item.lon != null)) && (
        <div className="lyra-discovery-country-row">
          {item.country && <CountryFlag country={item.country} size="md" showName />}
          {item.lat != null && item.lon != null && (
            <span className="lyra-discovery-coords">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10"></circle>
                <line x1="2" y1="12" x2="22" y2="12"></line>
                <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path>
              </svg>
              {formatCoord(item.lat!, true)}, {formatCoord(item.lon!, false)}
              <CopyButton text={`${formatCoord(item.lat!, true)}, ${formatCoord(item.lon!, false)}`} title="Copy coordinates" />
            </span>
          )}
        </div>
      )}

      {/* 4. Metadata tags (type + period) */}
      <SiteBadges category={item.site_type} period={item.period_name} periodStart={item.period_start} size="md" />
      {item.top_news_category && item.top_news_category !== 'general' && (
        <span className={`radar-category-chip radar-category-chip--${getCategoryGroup(item.top_news_category)}`}>
          {item.top_news_category.replace(/_/g, ' ')}
        </span>
      )}

      {/* 5. Thumbnail — click opens SitePopup (fallback to story screenshot) */}
      {(item.thumbnail_url || item.screenshot_url) && (
        <div
          className="lyra-discovery-image-wrap lyra-image-clickable"
          key={item.thumbnail_url || item.screenshot_url}
          onClick={() => onViewSite?.(radarItemToSiteData(item))}
        >
          <LazyImage
            src={(item.thumbnail_url || item.screenshot_url)!}
            fallbackSrc={item.thumbnail_url && item.screenshot_url ? item.screenshot_url : undefined}
            alt={item.display_name || ''}
            className="lyra-discovery-image"
            loading={priority ? 'eager' : 'lazy'}
            fetchPriority={priority ? 'high' : 'auto'}
            onError={(e) => {
              // Hide entire image wrapper if all sources fail
              const wrap = (e.target as HTMLElement).closest('.lyra-discovery-image-wrap')
              if (wrap) (wrap as HTMLElement).style.display = 'none'
            }}
          />
          <div className="lyra-image-hover-overlay">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="16" x2="12" y2="12" />
              <line x1="12" y1="8" x2="12.01" y2="8" />
            </svg>
            <span>Site Details</span>
          </div>
        </div>
      )}

      {/* 6. Description */}
      {item.description && (
        <div className="lyra-discovery-description-section">
          <p className="lyra-discovery-description lyra-description-clamped">
            {item.description}
          </p>
        </div>
      )}

      {/* 7. External links row */}
      {(item.wikipedia_url || item.wikidata_id || item.commons_url) && (
        <div className="lyra-wiki-links-row">
          {item.wikipedia_url && (
            <a
              href={item.wikipedia_url}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link"
            >
              <img src="https://www.google.com/s2/favicons?domain=wikipedia.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Wikipedia
            </a>
          )}
          {item.wikidata_id && (
            <a
              href={`https://www.wikidata.org/wiki/${item.wikidata_id}`}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link lyra-wikidata-link"
            >
              <img src="https://www.google.com/s2/favicons?domain=wikidata.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Wikidata
            </a>
          )}
          {item.commons_url && (
            <a
              href={item.commons_url}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link lyra-wikidata-link"
            >
              <img src="https://www.google.com/s2/favicons?domain=commons.wikimedia.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Commons
            </a>
          )}
        </div>
      )}

      {/* 8. Score breakdown */}
      <ScoreBreakdown item={item} />

      <RadarSourceReview existing={item.reviewed_sources ?? []} onSave={onSaveSources} />

      {/* 8a. Founder review actions — any enriched item */}
      {item.enrichment_status === 'enriched' && onApprove && onDismiss && onMerge && (
        <div className="radar-review-actions">
          <button className="lyra-promote-btn" onClick={() => setShowApprove(true)}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
            Approve
          </button>
          <button className="radar-merge-btn" onClick={() => setShowMerge(true)}>
            Merge
          </button>
          {confirmDismiss ? (
            <button
              className="radar-dismiss-btn radar-dismiss-confirm"
              onClick={() => { setConfirmDismiss(false); onDismiss(item.id) }}
              onBlur={() => setConfirmDismiss(false)}
            >
              Confirm reject?
            </button>
          ) : (
            <button className="radar-dismiss-btn" onClick={() => setConfirmDismiss(true)}>
              Reject
            </button>
          )}
        </div>
      )}
      {showApprove && onApprove && (
        <ApproveModal
          item={item}
          onSubmit={(overrides) => onApprove(item.id, overrides)}
          onClose={() => setShowApprove(false)}
        />
      )}
      {showMerge && onMerge && (
        <MergeModal
          itemName={item.display_name}
          nearbyAnSite={item.nearby_an_site}
          onMerge={(siteId) => onMerge(item.id, siteId)}
          onClose={() => setShowMerge(false)}
        />
      )}

      {/* 8.5. External sources — collapsed by default */}
      {item.external_sources && item.external_sources.length > 0 && (
        <div className="lyra-collapsible">
          <button
            className="lyra-collapsible-header"
            onClick={() => setSourcesExpanded(!sourcesExpanded)}
          >
            <span className="lyra-collapsible-arrow">{sourcesExpanded ? '\u25BE' : '\u25B8'}</span>
            Sources ({item.external_sources.length})
          </button>
          {sourcesExpanded && (
            <div className="lyra-discovery-sources">
              {item.external_sources.map((src) => (
                <span key={`${src.source_id}-${src.site_id}`} className="lyra-source-chip">
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 2L2 7l10 5 10-5-10-5z" />
                    <path d="M2 17l10 5 10-5" />
                    <path d="M2 12l10 5 10-5" />
                  </svg>
                  <span className="lyra-source-name">{src.name}</span>
                  {src.source_url && (
                    <a
                      href={src.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="lyra-source-link"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                        <polyline points="15 3 21 3 21 9" />
                        <line x1="10" y1="14" x2="21" y2="3" />
                      </svg>
                    </a>
                  )}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {(item.evidence.length > 0 || item.facts.length > 0) && (
        <details className="rd-detail-body rd-review-evidence">
          <summary>Evidence and leads · {item.unique_videos} videos</summary>
          <RadarSources item={item} />
        </details>
      )}
    </div>
  )
}

type View = 'proposals' | 'radar' | 'discover'
function currentView(): View {
  if (location.hash === '#radar') return 'radar'
  if (location.hash === '#discover' || location.hash.startsWith('#item=')) return 'discover'
  return 'proposals'
}

function useProtectedRadar<T>(path: string | null, token: string, version: number) {
  const [data, setData] = useState<{ path: string; version: number; value: T } | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    setFailed(false)
    setData(null)
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    fetch(config.api.baseUrl + '/radar/' + path, {
      headers: { Authorization: 'Bearer ' + token }, cache: 'no-store', signal,
    }).then(response => {
      if (!response.ok) throw new Error('HTTP ' + response.status)
      return response.json()
    }).then(value => {
      if (!signal.aborted) setData({ path, version, value })
    }).catch(() => { if (!signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [path, token, version, attempt])
  return {
    value: data && data.path === path && data.version === version ? data.value : null,
    fallback: failed ? <p role="alert">Could not load radar. <button onClick={() => retry(n => n + 1)}>Retry</button></p> : <p>Loading…</p>,
  }
}

function FounderQueues({ token, view }: { token: string; view: 'proposals' | 'radar' }) {
  const pane = useRef<HTMLDivElement>(null)
  const [columns, setColumns] = useState(1)
  const [site, setSite] = useState<SiteData | null>(null)
  const [candidateId, open] = useState<string | null>(null)
  const [version, reload] = useState(0)
  const [message, setMessage] = useState('')
  const [saved, setSaved] = useState(false)
  const [filters, setFilters] = useState({
    status: 'enriched', min_mentions: '0', sort_by: 'score', news_category: 'all', hide_speculative: 'false',
  })
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ page: String(page), page_size: '50', ...filters })
  const list = useProtectedRadar<RadarResponse>(view === 'radar' ? 'list?' + params : null, token, version)
  const candidate = useProtectedRadar<RadarItem>(candidateId ? 'item/' + encodeURIComponent(candidateId) : null, token, version)

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      setColumns(Math.max(1, Math.floor((entry.contentRect.width + 12) / (MIN_COLUMN_PX + 12))))
    })
    observer.observe(pane.current!)
    return () => observer.disconnect()
  }, [])

  async function decide(item: RadarItem, action: 'dismiss' | 'promote' | 'merge' | 'sources', body?: object): Promise<string | null> {
    try {
      if (!item.review_version) return 'Missing review version. Reload the page before reviewing.'
      const path = '/radar/' + encodeURIComponent(item.id) + '/' + action + '?review_version=' + encodeURIComponent(item.review_version)
      const response = await fetch(config.api.baseUrl + path, {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body && JSON.stringify(body),
      })
      if (!response.ok) {
        const { detail } = await response.json().catch(() => ({}))
        if (response.status !== 409) {
          if (Array.isArray(detail)) return detail.map(issue => issue.msg).join(' · ') || 'Check the submitted fields.'
          return String(detail?.message || detail || 'HTTP ' + response.status)
        }
        setSaved(false)
        setMessage((typeof detail === 'string' ? detail : 'This candidate changed.') + ' Refreshing the queue.')
      } else {
        setSaved(action === 'sources')
        setMessage(action === 'sources' ? 'Sources saved for automatic review.' : '')
      }
      open(null)
      reload(n => n + 1)
      return null
    } catch (e) {
      return e instanceof Error ? e.message : 'Network error'
    }
  }

  function card(item: RadarItem, priority = false) {
    const canReviewSources = item.source_review_eligible === true && item.source === 'lyra' &&
      item.enrichment_status === 'enriched' && item.review_version && !item.site_id &&
      item.location_conflict === false && !item.location_hold && !item.is_speculative
    return <RadarCard key={item.id + '/' + item.review_version} item={item} priority={priority} onViewSite={setSite}
      onSaveSources={canReviewSources ? sources => decide(item, 'sources', { confirmed: true, sources }) : undefined}
      onApprove={(_, overrides) => decide(item, 'promote', Object.keys(overrides).length ? overrides : undefined)}
      onMerge={(_, siteId) => decide(item, 'merge', { site_id: siteId })}
      onDismiss={async () => {
        const error = await decide(item, 'dismiss')
        if (error) window.alert(error)
      }} />
  }

  function filter(key: keyof typeof filters, value: string) {
    setPage(1)
    setFilters(previous => ({ ...previous, [key]: value }))
  }

  return (
    <>
      {message && <div role={saved ? 'status' : 'alert'} className="rd-message">{message}<button onClick={() => setMessage('')}>Dismiss</button></div>}
      <div className="radar-split-cards" ref={pane} style={{ ['--radar-column-width' as string]: MIN_COLUMN_PX + 'px' }}>
        <AiNoticeBanner />
        {view === 'proposals' ? (
          <Suspense fallback={<p>Loading review queue…</p>}>
            <ProposalsReview key={version} token={token} isFounder onViewSite={setSite} columnCount={columns} onNavigateRadar={open} />
          </Suspense>
        ) : (
          <>
            <div className="rd-filters">
              <label>Status<select value={filters.status} onChange={e => filter('status', e.target.value)}>
                <option value="enriched">To review</option><option value="added">Added</option>
                <option value="rejected">Rejected</option><option value="all">All</option>
              </select></label>
              <label>Sort by<select value={filters.sort_by} onChange={e => filter('sort_by', e.target.value)}>
                <option value="score">Completeness</option><option value="mentions">Mentions</option>
                <option value="recency">Recent</option>
              </select></label>
              <label>Min. mentions<select value={filters.min_mentions} onChange={e => filter('min_mentions', e.target.value)}>
                {[0, 2, 3, 5, 10].map(n => <option key={n}>{n}</option>)}
              </select></label>
              <label>Category<select value={filters.news_category} onChange={e => filter('news_category', e.target.value)}>
                <option value="all">All</option>
                {Object.keys(CATEGORY_GROUPS).map(key => <option key={key} value={key}>{key.replace(/_/g, ' ')}</option>)}
              </select></label>
              <label className="rd-check"><input type="checkbox" checked={filters.hide_speculative === 'true'}
                onChange={e => filter('hide_speculative', String(e.target.checked))} />Hide speculative</label>
            </div>
            {list.value ? <>
              <div className="rd-pagination">
                <button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
                Page {page} · {list.value.total_count} results
                <button disabled={!list.value.has_more} onClick={() => setPage(page + 1)}>Next</button>
              </div>
              <div className="lyra-discoveries-grid">
                {Array.from({ length: columns }, (_, column) => (
                  <div key={column} className="lyra-discoveries-column">
                    {list.value!.items.filter((_, i) => i % columns === column).map((item, row) => card(item, !row))}
                  </div>
                ))}
              </div>
            </> : list.fallback}
          </>
        )}
      </div>
      {candidateId && (
        <div className="rd-review-overlay" role="dialog" aria-label="Review candidate"
          onKeyDown={e => { if (e.key === 'Escape' && !site && !e.defaultPrevented) open(null) }}>
          <div className="rd-review-body">
            <button autoFocus className="rd-close" onClick={() => open(null)}>Close ×</button>
            {candidate.value ? card(candidate.value, true) : candidate.fallback}
          </div>
        </div>
      )}
      {site && <SitePopupOverlay site={site} onClose={() => setSite(null)} />}
    </>
  )
}

export default function LyraRadarPage() {
  const [profile, showProfile] = useState(false)
  const [view, setView] = useState(currentView)
  const { user, token } = useAuth()
  const founderToken = user?.is_founder ? token : null
  useEffect(() => {
    const change = () => setView(currentView())
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])

  return (
    <div className="lyra-discoveries-page">
      <PageHeader currentPage="radar" speechBubble="New places and evidence from Lyra’s video research"
        onAvatarClick={() => showProfile(true)}>
        <span className="page-header-title">Radar</span>
      </PageHeader>
      {founderToken && (
        <nav className="rd-founder-tabs" aria-label="Radar sections">
          {([['proposals', 'Review queue'], ['radar', 'Radar history'], ['discover', 'Discover']] as const).map(([key, title]) =>
            <button key={key} aria-pressed={key === view} onClick={() => {
              history.replaceState(null, '', '#' + key)
              setView(key)
            }}>{title}</button>)}
        </nav>
      )}
      {founderToken && view !== 'discover'
        ? <FounderQueues key={view} token={founderToken} view={view} />
        : <RadarDiscover />}
      {profile && <Suspense fallback={null}><LyraProfileModal onClose={() => showProfile(false)} /></Suspense>}
    </div>
  )
}
