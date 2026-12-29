import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import { config } from '../config'
import { timeAgo } from '../utils/formatters'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import PageHeader from '../components/layout/PageHeader'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import { useAuth } from '../contexts/AuthContext'
import type { SiteData } from '../data/sites'
import { ApproveModal, MergeModal } from '../components/RadarReviewModals'
import RadarDiscover, { RadarSources, type Evidence } from './RadarDiscover'
import RadarSourceReview, { type ReviewedSource, type SourceDraft } from './RadarSourceReview'
import { CATEGORY_GROUPS, RadarCardContent, siteSource, type RadarCardData, type ReviewNotes } from './RadarCardContent'
import './LyraRadarPage.css'

const LyraProfileModal = lazy(() => import('../components/LyraProfileModal'))
const ProposalsReview = lazy(() => import('../components/ProposalsReview'))

interface ExternalSource {
  source_id: string
  site_id: string
  name: string
  source_url: string | null
}

interface RadarItem extends RadarCardData, ReviewNotes {
  id: string
  source: string
  review_version: string
  source_review_eligible?: boolean
  reviewed_sources?: ReviewedSource[]
  location_hold?: boolean
  site_id?: string | null
  period_end: number | null
  description: string | null
  facts: string[]
  evidence: Evidence[]
  unique_videos: number
  unique_channels: number
  last_mentioned: string | null
  external_sources: ExternalSource[]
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

function radarItemToSiteData(item: RadarItem): SiteData {
  return {
    // A published entry has its own ID in the site database.
    id: item.site_id || item.id,
    title: item.display_name || 'Unknown Site',
    coordinates: [item.lon ?? NaN, item.lat ?? NaN],
    category: item.site_type || 'Unknown',
    period: item.period_name || 'Unknown',
    periodStart: item.period_start,
    location: item.country || '',
    description: item.description || '',
    sourceId: siteSource(item.source),
    sourceUrl: item.wikipedia_url || undefined,
  }
}

type ReviewForm = 'approve' | 'merge'

function RadarCard({ item, sourceDraft, onSourceDraft, onViewSite, onReview, onDismiss, onSaveSources, priority = false }: {
  item: RadarItem
  sourceDraft?: SourceDraft
  onSourceDraft: (draft: SourceDraft) => void
  /** A card of the first row: its thumbnail is on screen at load and is the
   *  page's largest paint, so it loads at once and ahead of the rest. */
  priority?: boolean
  onViewSite?: (site: SiteData) => void
  onReview: (form: ReviewForm) => void
  onDismiss: () => void
  onSaveSources?: (sources: ReviewedSource[]) => Promise<string | null>
}) {
  const [sourcesExpanded, setSourcesExpanded] = useState(false)
  const [confirmDismiss, setConfirmDismiss] = useState(false)

  return (
    <div className="lyra-discovery-card">
      {/* Last seen — lower right corner */}
      {item.last_mentioned && (
        <span className="lyra-last-seen-corner" title={`Last mentioned ${new Date(item.last_mentioned).toLocaleString()}`}>{timeAgo(item.last_mentioned)}</span>
      )}

      <RadarCardContent item={item} review={item} priority={priority}
        onOpen={() => onViewSite?.(radarItemToSiteData(item))} />

      <RadarSourceReview existing={item.reviewed_sources ?? []} draft={sourceDraft} onDraft={onSourceDraft} onSave={onSaveSources} />

      {/* Founder review actions */}
      {item.enrichment_status === 'enriched' && (
        <div className="radar-review-actions">
          <button className="lyra-promote-btn" onClick={() => onReview('approve')}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
            Approve
          </button>
          <button className="radar-merge-btn" onClick={() => onReview('merge')}>
            Merge
          </button>
          {confirmDismiss ? (
            <button
              className="radar-dismiss-btn radar-dismiss-confirm"
              onClick={() => { setConfirmDismiss(false); onDismiss() }}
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

      {/* External sources */}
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
  // The open form belongs to the page: a decision on another candidate reloads the cards under it.
  const [review, setReview] = useState<{ form: ReviewForm; item: RadarItem } | null>(null)
  const [version, reload] = useState(0)
  const [message, setMessage] = useState('')
  const [saved, setSaved] = useState(false)
  // Sources typed per candidate until the API confirms them. Every decision and conflict reloads
  // the cards, and a new card starts with its draft.
  const sourceDrafts = useRef(new Map<string, SourceDraft>())
  const [filters, setFilters] = useState({
    status: 'enriched', min_mentions: '0', sort_by: 'score', news_category: 'all', hide_speculative: 'false',
  })
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ page: String(page), page_size: '50', ...filters })
  const list = useProtectedRadar<RadarResponse>(view === 'radar' ? 'list?' + params : null, token, version)
  // Its own decision closes the candidate, so the decisions on others need not reload it.
  const candidate = useProtectedRadar<RadarItem>(candidateId ? 'item/' + encodeURIComponent(candidateId) : null, token, 0)
  // A decision can take the last entry off the last page.
  const pastEnd = page > 1 && list.value?.items.length === 0

  useEffect(() => {
    if (pastEnd) setPage(page - 1)
  }, [pastEnd, page])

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
        setMessage((typeof detail === 'string' ? detail : 'This candidate changed.') + ' Refreshing the queue.' +
          (action === 'sources' ? ' Your entered sources are kept.' : ''))
      } else {
        if (action === 'sources') sourceDrafts.current.delete(item.id)
        setSaved(action === 'sources')
        setMessage(action === 'sources' ? 'Sources saved for automatic review.' : '')
      }
      open(current => current === item.id ? null : current)
      setReview(current => current?.item.id === item.id ? null : current)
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
      sourceDraft={sourceDrafts.current.get(item.id)} onSourceDraft={draft => sourceDrafts.current.set(item.id, draft)}
      onSaveSources={canReviewSources ? sources => decide(item, 'sources', { confirmed: true, sources }) : undefined}
      onReview={form => setReview({ form, item })}
      onDismiss={async () => {
        const error = await decide(item, 'dismiss')
        if (error) window.alert(error)
      }} />
  }

  function reviewForm() {
    if (!review) return null
    const { form, item } = review
    // A late answer can reach a form that another one has replaced.
    const onClose = () => setReview(current => current === review ? null : current)
    return form === 'approve'
      ? <ApproveModal key={item.id} item={item} onClose={onClose}
          onSubmit={overrides => decide(item, 'promote', Object.keys(overrides).length ? overrides : undefined)} />
      : <MergeModal key={item.id} itemName={item.display_name} nearbyAnSite={item.nearby_an_site} onClose={onClose}
          onMerge={siteId => decide(item, 'merge', { site_id: siteId })} />
  }

  function closeCandidate() {
    open(null)
    setReview(null)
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
            <ProposalsReview radarVersion={version} token={token} isFounder onViewSite={setSite} columnCount={columns} onNavigateRadar={open} />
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
            {list.value && !pastEnd ? <>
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
      {candidateId ? (
        <div className="rd-review-overlay" role="dialog" aria-label="Review candidate"
          onKeyDown={e => { if (e.key === 'Escape' && !site && !e.defaultPrevented) closeCandidate() }}>
          <div className="rd-review-body">
            <button autoFocus className="rd-close" onClick={closeCandidate}>Close ×</button>
            {candidate.value ? card(candidate.value, true) : candidate.fallback}
          </div>
          {reviewForm()}
        </div>
      ) : reviewForm()}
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
