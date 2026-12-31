/**
 * TheoPage — Theodore Furcade Research Lab.
 * 4-stage research wizard: Topic -> Sources -> Specialists -> Launch
 * Plus results list with live streaming and report overlays.
 * Auth-gated: logged-out users see the public library; logged-in users get the full wizard.
 */

import { useState, useEffect, useCallback, useRef, lazy, Suspense } from 'react'
import { config } from '../config'
import { useAuth } from '../contexts/AuthContext'
import { copyText } from '../utils/copyText'
import { readPreference, savePreference } from '../components/lyra/preferences'
import { isAuthRejection } from '../contexts/authToken'
import { formatDurationMs, timeAgo } from '../utils/formatters'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import PageHeader from '../components/layout/PageHeader'
import '../styles/theo.css'
import '../styles/paper-article.css'
import QualityBadge, { type QualityScore } from '../components/theo/QualityBadge'
import PaperCard from '../components/theo/PaperCard'
import LiveResearchPanel from '../components/theo/LiveResearchPanel'
import { NervLoadingBar } from '../components/NervLoadingBar'

const TheoReportOverlay = lazy(() => import('../components/theo/TheoReportOverlay'))
const TheoResearchLive = lazy(() => import('../components/theo/TheoResearchLive'))

/** Owner-list badge text for a research row. 'researched' is a finished Theo run
 *  whose dossier waits for the Claude write (spec 2.5). */
export function researchStatusLabel(status: string): string {
  switch (status) {
    case 'completed': return 'Done'
    case 'failed': return 'Failed'
    case 'cancelled': return 'Cancelled'
    case 'researched': return 'Researched · awaiting write'
    default: return status
  }
}

// ---------------------------------------------------------------------------
// Tutorial hints — shown until the user publishes their first paper
// ---------------------------------------------------------------------------

const PUBLISHED_KEY = 'theo_has_published'

function TutorialHint({ children, step }: { children: React.ReactNode; step?: string }) {
  const show = !readPreference(PUBLISHED_KEY, false)
  const [dismissed, setDismissed] = useState(false)
  if (!show || dismissed) return null
  return (
    <div className="theo-tutorial-hint">
      {step && <span className="theo-tutorial-step">{step}</span>}
      <div className="theo-tutorial-body">{children}</div>
      <button className="theo-tutorial-dismiss" onClick={() => setDismissed(true)} aria-label="Dismiss hint">✕</button>
    </div>
  )
}

function TruncatedQuestion({ text, max = 200 }: { text: string; max?: number }) {
  const truncated = text.length > max ? text.slice(0, max) + '...' : text
  return (
    <span className="theo-card-question">
      {truncated}
      <button
        className="theo-copy-question"
        onClick={e => { e.stopPropagation(); void copyText(text) }}
        title="Copy full prompt"
        aria-label="Copy full prompt"
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
      </button>
    </span>
  )
}

const SPECIALIST_PFPS: Record<string, string> = {
  field_archaeologist: 'artemis-greenleaf.webp',
  ceramic_analyst: 'carina-firetail.webp',
  lithics_specialist: 'nova-stonepaw.webp',
  bioarchaeologist: 'arcturus-frostbite.webp',
  geoarchaeologist: 'gaia-earthsong.webp',
  dating_specialist: 'chronos-timewalker.webp',
  epigrapher: 'astra-quilldancer.webp',
  ancient_historian: 'aeon-timegazer.webp',
  anthropologist: 'libra-balancerider.webp',
  underwater_archaeologist: 'thalassa-seaglider.webp',
  remote_sensing_expert: 'hyperion-techspine.webp',
  conservation_specialist: 'elara-lightweaver.webp',
  archaeobotanist: 'mira-petalweaver.webp',
  numismatist: 'mercury-silversurge.webp',
  archaeoastronomer: 'pleiades-starchaser.webp',
  zooarchaeologist: 'leo-blazeclaw.webp',
  classical_archaeologist: 'helios-lightbringer.webp',
  prehistorian: 'eos-dawnseeker.webp',
  geologist: 'titan-stoneshard.webp',
  paleoclimatologist: 'rhea-stormweaver.webp',
  ancient_dna_specialist: 'spectra-prismshifter.webp',
  archaeometallurgist: 'talos-ironsight.webp',
  volcanologist: 'solara-emberwave.webp',
  alternative_history_researcher: 'nox-shadowmender.webp',
  comparative_mythologist: 'spica-dreamweaver.webp',
  esoteric_traditions_scholar: 'vesper-twilightbound.webp',
  anomalous_phenomena_analyst: 'nix-voidseeker.webp',
  physicist: 'pulsar-quickscale.webp',
  archaeochemist: 'pandora-luminescent.webp',
  paleoanthropologist: 'osiris-spiritbound.webp',
  structural_engineer: 'aegis-steelmane.webp',
  historical_linguist: 'lyre-moonstrider.webp',
  architect: 'seraphina-skygazer.webp',
}

const ADAPTER_GROUP_ORDER = ['internal', 'academic', 'heritage', 'web'] as const
const ADAPTER_GROUP_LABELS: Record<string, string> = {
  internal: 'Internal',
  academic: 'Academic',
  heritage: 'Heritage',
  web: 'Web',
}

// The bounds of ResearchSubmitRequest.question in api/routes/theo.py. The 200
// characters of the topic check are a separate, stricter request to the writer.
const PROMPT_MIN = 10
const PROMPT_MAX = 4000
const TOPIC_MIN = 200

/** The length the API sees: trimmed, in code points and not in UTF-16 units. */
function promptLength(prompt: string): number {
  return [...prompt.trim()].length
}

function isValidPrompt(prompt: string): boolean {
  const length = promptLength(prompt)
  return length >= PROMPT_MIN && length <= PROMPT_MAX
}

interface AuthUser {
  username: string
  discord_id: string
  avatar_url: string | null
  has_researcher_role: boolean
}

interface SpecialistInfo {
  id: string
  name: string
  title: string
  domain: string
  perspective: string
}

interface SpecialistCategories {
  'Archaeological Core': SpecialistInfo[]
  'Interdisciplinary Science': SpecialistInfo[]
  'Fringe / Alternative': SpecialistInfo[]
}

interface AdapterInfo {
  label: string
  icon: string
  favicon: string
  group: string
}

type AdapterData = Record<string, AdapterInfo>

interface ResearchItem {
  id: string
  question: string
  status: string
  sites_found: number
  tools_used: number
  duration_ms: number | null
  error_message: string | null
  created_at: string | null
  started_at: string | null
  completed_at: string | null
  is_public: boolean
  approved_by: string | null
  quality_score?: QualityScore | null
}

interface FullResearch extends ResearchItem {
  slug: string | null
  result: { report: string; sites_found: number; tools_used: number; total_tokens: number; duration_ms: number; quality_score?: QualityScore | null; edited_at?: string | null } | null
  pipeline_trace: Array<{ stage?: string; status?: string; duration_ms?: number }> | null
  total_tokens: number
}

interface DuplicateMatch {
  paper_title: string
  paper_slug: string
  author_username: string
  score: number
  best_section_title: string
}

interface PublicPaper {
  id: string
  slug: string
  title: string
  question: string
  published_by: string
  author_avatar: string | null
  published_at: string
  sites_found: number
  duration_ms: number | null
  card_description: string
  cover_url: string
  quality_score?: QualityScore | null
}

interface PublicPaperFull {
  slug: string
  question: string
  published_by: string
  published_at: string
  result: { report: string; title?: string; sites_found: number; tools_used: number; total_tokens: number; duration_ms: number; quality_score?: QualityScore | null }
  sites_found: number
  tools_used: number
  duration_ms: number | null
}

const DRAFT_KEYS = ['question', 'video_ids', 'web_urls', 'disabled_adapters'] as const
type DraftKey = typeof DRAFT_KEYS[number]

function readDraft() {
  let unavailable = false
  function read(key: DraftKey) {
    try { return sessionStorage.getItem('theo_' + key) }
    catch { unavailable = true; return null }
  }
  function list(key: DraftKey): string[] {
    const raw = read(key)
    if (raw === null) return []
    try {
      const values = JSON.parse(raw)
      if (Array.isArray(values) && values.every(value => typeof value === 'string')) return values
    } catch { /* Report the unreadable draft below. */ }
    unavailable = true
    return []
  }
  return {
    question: read('question') ?? '',
    videos: list('video_ids'),
    urls: list('web_urls'),
    disabled: new Set(list('disabled_adapters')),
    unavailable,
  }
}

class TheoRequestError extends Error {}

async function theoRequest(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`${config.api.baseUrl}/theo/${path}`, init)
  if (response.ok) return response
  const detail = (await response.json().catch(() => null))?.detail
  const message = typeof detail === 'string' ? detail : detail?.hint ?? detail?.error
  throw new TheoRequestError(typeof message === 'string' && message ? message : `HTTP ${response.status}`)
}

function useTheoOptions<T>(resource: 'adapters' | 'specialists') {
  const [state, setState] = useState<'idle' | 'loading' | 'failed' | { data: T }>('idle')
  const load = useCallback(async () => {
    if (typeof state === 'object' || state === 'loading') return
    setState('loading')
    try {
      const data = await (await theoRequest(resource)).json()
      if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Invalid options')
      setState({ data })
    } catch {
      setState('failed')
    }
  }, [resource, state])
  return { data: typeof state === 'object' ? state.data : null, status: state, load }
}

type TopicCheck =
  | { status: 'idle' | 'checking' | 'duplicates' }
  | { status: 'rejected' | 'failed'; reason: string }
  | { status: 'accepted'; matches: DuplicateMatch[] | null }

function AuthLoading() {
  return (
    <div className="theo-page">
      <PageHeader currentPage="theo">
        <a href="/theo.html#research-library" className="page-header-title">Research</a>
      </PageHeader>
      <div className="theo-auth-loading">
        <div className="theo-skeleton-bar" style={{ width: '60%', margin: '0 auto 10px' }} />
        <div className="theo-skeleton-bar" style={{ width: '40%', margin: '0 auto 10px' }} />
        <div className="theo-skeleton-bar" style={{ width: '50%', margin: '0 auto' }} />
      </div>
    </div>
  )
}

export default function TheoPage() {
  const { token, isLoading } = useAuth()
  if (isLoading && !token) return <AuthLoading />
  return <TheoSession token={token} />
}

function TheoSession({ token }: { token: string | null }) {
  const [profile, setProfile] = useState<AuthUser | 'loading' | 'unavailable' | null>(token ? 'loading' : null)
  const authUser = typeof profile === 'object' ? profile : null
  const getAuthHeaders = useCallback((): Record<string, string> =>
    token ? { Authorization: `Bearer ${token}` } : {}, [token])

  // Wizard state — 4 steps: Topic, Sources, Specialists, Launch
  const [wizardStep, setWizardStep] = useState<1 | 2 | 3 | 4>(1)
  const [draft] = useState(readDraft)
  const [draftError, setDraftError] = useState(draft.unavailable)
  const [question, setQuestion] = useState(draft.question)
  const storeDraft = useCallback((key: DraftKey, value: string | string[] | null) => {
    try {
      if (value === null) sessionStorage.removeItem('theo_' + key)
      else sessionStorage.setItem('theo_' + key, typeof value === 'string' ? value : JSON.stringify(value))
    } catch {
      setDraftError(true)
    }
  }, [])

  // Stage 2: YouTube video IDs, web sources and adapters
  const [videoIds, setVideoIds] = useState(draft.videos)
  const [videoInput, setVideoInput] = useState('')
  const [webUrls, setWebUrls] = useState(draft.urls)
  const [webUrlInput, setWebUrlInput] = useState('')
  const { data: adapterData, status: adapterStatus, load: loadAdapters } = useTheoOptions<AdapterData>('adapters')
  const [disabledAdapters, setDisabledAdapters] = useState(draft.disabled)

  // A duplicate search is advisory. Its failure is distinct from finding no matches.
  const [topic, setTopic] = useState<TopicCheck>({ status: 'idle' })
  const checkingDuplicates = topic.status === 'duplicates'
  const topicAccepted = checkingDuplicates || topic.status === 'accepted'
  const checkingRelevance = topic.status === 'checking' || checkingDuplicates
  const duplicateMatches = topic.status === 'accepted' ? topic.matches : null
  const topicCheck = useRef<AbortController | null>(null)
  useEffect(() => () => topicCheck.current?.abort(), [])

  // Stage 3: specialists
  // specialistMode removed — all specialists shown, user deselects to exclude
  const { data: specialistData, status: specialistStatus, load: loadSpecialists } = useTheoOptions<SpecialistCategories>('specialists')
  const [excludedSpecialists, setExcludedSpecialists] = useState<Set<string>>(new Set())

  // Submission
  const [submitting, setSubmitting] = useState(false)
  const [showTips, setShowTips] = useState(false)

  // Personal results list
  const [items, setItems] = useState<ResearchItem[]>([])
  const [listStatus, setListStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  const listRequest = useRef<AbortController | null>(null)
  const [viewingId, setViewingId] = useState<string | null>(null)
  const [viewingData, setViewingData] = useState<FullResearch | null>(null)
  const [viewingStartEditing, setViewingStartEditing] = useState(false)
  const [notifGranted, setNotifGranted] = useState(false)
  const [liveOverlayId, setLiveOverlayId] = useState<string | null>(null)
  const [liveOverlayQuestion, setLiveOverlayQuestion] = useState('')
  const [liveOverlayStartedAt, setLiveOverlayStartedAt] = useState('')
  const [liveOverlayClosed, setLiveOverlayClosed] = useState<Set<string>>(new Set())

  // Public library
  const [publicPapers, setPublicPapers] = useState<PublicPaper[]>([])
  const [publicTotal, setPublicTotal] = useState<number | null>(null)
  const [publicStatus, setPublicStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  const loadingPublic = publicStatus === 'loading'
  const publicRequest = useRef<AbortController | null>(null)
  const [publicReportData, setPublicReportData] = useState<PublicPaperFull | null>(null)

  // Toast notifications
  const [toast, setToast] = useState<{ msg: string; type: 'ok' | 'error' } | null>(null)

  const inputRef = useRef<HTMLTextAreaElement>(null)
  const prevStatusRef = useRef<Map<string, string>>(new Map())

  // Auto-dismiss toast after 3 seconds
  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 3000)
    return () => clearTimeout(t)
  }, [toast])

  // Theo refreshes Discord roles separately from the shared user profile. AuthProvider replaces
  // the page for another account, so an open edit survives only a new login of its own account.
  useEffect(() => {
    setProfile(token ? 'loading' : null)
    if (!token) return
    const controller = new AbortController()
    const { signal } = controller
    fetch(`${config.api.baseUrl}/theo/me`, { headers: getAuthHeaders(), signal })
      .then(async response => {
        if (isAuthRejection(response.status)) return null
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const data = await response.json()
        if (!data?.username) throw new Error('Missing Theo profile')
        return data
      })
      .then(data => { if (!signal.aborted) setProfile(data) })
      .catch(() => { if (!signal.aborted) setProfile('unavailable') })
    return () => controller.abort()
  }, [token, getAuthHeaders])

  // Request notification permission
  useEffect(() => {
    if ('Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission().then(p => setNotifGranted(p === 'granted'))
    } else if ('Notification' in window) {
      setNotifGranted(Notification.permission === 'granted')
    }
  }, [])

  // A mutation can refresh the first page while a previous page is still loading.
  const fetchPublicPapers = useCallback(async (offset = 0) => {
    publicRequest.current?.abort()
    const controller = new AbortController()
    publicRequest.current = controller
    const { signal } = controller
    setPublicStatus('loading')
    try {
      const resp = await theoRequest(`public?offset=${offset}&limit=20`, { signal })
      const data: { papers: PublicPaper[]; total: number } = await resp.json()
      if (signal.aborted) return
      if (!Array.isArray(data.papers) || !Number.isInteger(data.total)) throw new Error('Invalid library')
      setPublicPapers(prev => offset ? [...prev, ...data.papers] : data.papers)
      setPublicTotal(data.total)
      setPublicStatus('ready')
    } catch {
      if (!signal.aborted) setPublicStatus('failed')
    }
  }, [])

  useEffect(() => {
    fetchPublicPapers()
    return () => publicRequest.current?.abort()
  }, [fetchPublicPapers])

  // Fetch personal research list
  const fetchList = useCallback(async () => {
    if (!authUser) return
    listRequest.current?.abort()
    const controller = new AbortController()
    listRequest.current = controller
    const { signal } = controller
    try {
      const resp = await theoRequest('research', { headers: getAuthHeaders(), signal })
      const data: ResearchItem[] = await resp.json()
      if (signal.aborted) return
      if (!Array.isArray(data)) throw new Error('Invalid research list')
      setItems(data)
      setListStatus('ready')

      if (notifGranted) {
        for (const item of data) {
          const prev = prevStatusRef.current.get(item.id)
          if (!prev || prev === item.status) continue
          if (item.status === 'researched') {
            new Notification('Theo finished his research', {
              body: `Dossier ready, the paper is written next: ${item.question.substring(0, 80)}`,
            })
          } else if (item.status === 'completed') {
            new Notification('Theo paper published', {
              body: item.question.substring(0, 100),
            })
          }
        }
      }
      const map = new Map<string, string>()
      for (const item of data) map.set(item.id, item.status)
      prevStatusRef.current = map
    } catch {
      if (!signal.aborted) setListStatus('failed')
    } finally {
      if (listRequest.current === controller) listRequest.current = null
    }
  }, [notifGranted, authUser, getAuthHeaders])

  // Only an explicit refresh can supersede an in-flight poll.
  useEffect(() => {
    if (!authUser) return
    fetchList()
    const poll = setInterval(() => { if (!listRequest.current) fetchList() }, 10000)
    return () => {
      clearInterval(poll)
      listRequest.current?.abort()
    }
  }, [fetchList, authUser])

  // --- YouTube URL parser ---
  function parseYouTubeIds(text: string): string[] {
    const patterns: RegExp[] = [
      /(?:youtube\.com\/(?:watch\?(?:[^&]*&)*v=|shorts\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/g,
    ]
    const ids: string[] = []
    for (const pattern of patterns) {
      let m: RegExpExecArray | null
      while ((m = pattern.exec(text)) !== null) {
        const id = m[1]
        if (!ids.includes(id)) ids.push(id)
      }
    }
    // Also match bare 11-char IDs not already captured
    const barePattern = /(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])/g
    let bm: RegExpExecArray | null
    while ((bm = barePattern.exec(text)) !== null) {
      const id = bm[1]
      if (!ids.includes(id)) ids.push(id)
    }
    return ids
  }

  function parseWebUrls(text: string): string[] {
    const urlPattern = /https?:\/\/[^\s<>"{}|\\^`[\]]+/gi
    const urls: string[] = []
    let m: RegExpExecArray | null
    while ((m = urlPattern.exec(text)) !== null) {
      const url = m[0].replace(/[.,;:!?)]+$/, '') // trim trailing punctuation
      // Skip YouTube URLs (handled separately)
      if (/youtube\.com|youtu\.be/i.test(url)) continue
      if (!urls.includes(url)) urls.push(url)
    }
    return urls
  }

  // Ignore responses for a question that has since been edited.
  function editQuestion(value: string) {
    topicCheck.current?.abort()
    setQuestion(value)
    setTopic({ status: 'idle' })
    storeDraft('question', value)
  }

  const handleCheckTopic = useCallback(async () => {
    topicCheck.current?.abort()
    const controller = new AbortController()
    topicCheck.current = controller
    const { signal } = controller
    const options = {
      signal,
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
      body: JSON.stringify({ question: question.trim() }),
    }
    setTopic({ status: 'checking' })
    try {
      const resp = await theoRequest('check-relevance', options)
      const data: { relevant: boolean; reason: string } = await resp.json()
      if (signal.aborted) return
      if (typeof data.relevant !== 'boolean') throw new Error('Invalid topic check')
      if (!data.relevant) {
        setTopic({ status: 'rejected', reason: data.reason })
        return
      }
    } catch (error) {
      if (!signal.aborted) setTopic({ status: 'failed', reason: error instanceof TheoRequestError ? error.message : 'Failed to check relevance' })
      return
    }

    setTopic({ status: 'duplicates' })
    try {
      const resp = await theoRequest('check-duplicates', options)
      const data: { matches: DuplicateMatch[] } = await resp.json()
      if (!signal.aborted) setTopic({ status: 'accepted', matches: Array.isArray(data.matches) ? data.matches : null })
    } catch {
      if (!signal.aborted) setTopic({ status: 'accepted', matches: null })
    }
  }, [question, getAuthHeaders])

  // --- Step 2 transition ---
  const goToStep2 = useCallback(() => {
    setWizardStep(2)
    loadAdapters()
  }, [loadAdapters])

  // --- Stage 3 transition ---
  const goToStep3 = useCallback(() => {
    setWizardStep(3)
    loadSpecialists()
  }, [loadSpecialists])

  // --- Stage 4: Submit ---
  const handleSubmit = useCallback(async () => {
    if (!isValidPrompt(question) || submitting) return
    setSubmitting(true)
    try {
      const finalPrompt = question.trim()
      const body: Record<string, unknown> = {
        question: finalPrompt,
        ...(videoIds.length > 0 ? { video_ids: videoIds } : {}),
        ...(webUrls.length > 0 ? { web_urls: webUrls } : {}),
        ...(disabledAdapters.size > 0 ? { disabled_adapters: Array.from(disabledAdapters) } : {}),
      }
      // Send excluded specialists if any were deselected
      if (excludedSpecialists.size > 0) {
        body.force_exclude = Array.from(excludedSpecialists)
      }

      const resp = await theoRequest('research', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify(body),
      })
      const result = await resp.json()
      if (!result?.id) throw new Error('Missing request ID')
      setLiveOverlayId(result.id)
      setLiveOverlayQuestion(finalPrompt)
      setLiveOverlayStartedAt('') // known once the worker claims the row

      // Reset wizard
      setQuestion('')
      setWizardStep(1)
      for (const key of DRAFT_KEYS) storeDraft(key, null)
      setVideoIds([])
      setVideoInput('')
      setWebUrls([])
      setWebUrlInput('')
      setDisabledAdapters(new Set())
      setTopic({ status: 'idle' })
      setExcludedSpecialists(new Set())
      fetchList()
    } catch (error) {
      setToast({ type: 'error', msg: error instanceof TheoRequestError
        ? error.message : 'Submission not confirmed. Check your research before submitting again.' })
    } finally {
      setSubmitting(false)
    }
  }, [question, videoIds, webUrls, disabledAdapters, submitting, excludedSpecialists, fetchList, getAuthHeaders, storeDraft])

  const showError = useCallback((error: unknown) => {
    setToast({ type: 'error', msg: error instanceof TheoRequestError ? error.message : 'Request failed. Check your research and try again.' })
  }, [])

  // Both cancellation and deletion use DELETE. Only a deleted paper may have been public.
  const removeResearch = useCallback(async (id: string, action: 'cancel' | 'delete') => {
    const verb = action === 'cancel' ? 'Cancel' : 'Delete'
    if (!window.confirm(`${verb} this research? This cannot be undone.`)) return
    try {
      await theoRequest(`research/${id}`, { method: 'DELETE', headers: getAuthHeaders() })
      fetchList()
      if (action === 'delete') fetchPublicPapers()
    } catch (error) { showError(error) }
  }, [getAuthHeaders, fetchList, fetchPublicPapers, showError])

  const changePublication = useCallback(async (id: string, action: 'publish' | 'unpublish') => {
    const prompt = action === 'publish'
      ? 'Publish this research to the public library?\n\nIt will be visible to everyone on the site with your name as author, and used as a citation source in future research.'
      : 'Remove this paper from the public library? It will remain in your private results.'
    if (!window.confirm(prompt)) return
    try {
      await theoRequest(`research/${id}/${action}`, { method: 'POST', headers: getAuthHeaders() })
      if (action === 'publish') {
        savePreference(PUBLISHED_KEY, true)
        setToast({ msg: 'Published to the public library', type: 'ok' })
      }
      fetchList()
      fetchPublicPapers()
    } catch (error) { showError(error) }
  }, [getAuthHeaders, fetchList, fetchPublicPapers, showError])

  const handleRetry = useCallback(async (item: ResearchItem) => {
    try {
      await theoRequest('research', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({ question: item.question }),
      })
      fetchList()
    } catch (error) { showError(error) }
  }, [getAuthHeaders, fetchList, showError])

  const handleView = useCallback(async (id: string, startEditing = false) => {
    try {
      const resp = await theoRequest(`research/${id}`, { headers: getAuthHeaders() })
      const data: FullResearch = await resp.json()
      if (!data.result) throw new Error('Missing report')
      setViewingData(data)
      setViewingId(id)
      setViewingStartEditing(startEditing)
    } catch (error) { showError(error) }
  }, [getAuthHeaders, showError])

  // The server dates the edit, so its date is unknown until the paper is opened again.
  const handleReportChange = useCallback((report: string) => {
    setViewingData(prev => prev?.result ? { ...prev, result: { ...prev.result, report, edited_at: null } } : prev)
  }, [])

  const handleCloseReport = useCallback(() => {
    setViewingId(null)
    setViewingData(null)
    setViewingStartEditing(false)
    setPublicReportData(null)
    document.title = 'Theodore Furcade — Ancient Nerds Research'
  }, [])

  // Duplicate card: read a public match
  const handleReadDuplicateMatch = useCallback(async (slug: string) => {
    try {
      const resp = await theoRequest(`public/${slug}`)
      const data: PublicPaperFull = await resp.json()
      if (!data.result) throw new Error('Missing report')
      setPublicReportData(data)
    } catch (error) { showError(error) }
  }, [showError])

  // Auto-open live overlay for running research, and give an open one its start
  useEffect(() => {
    const running = items.find(i => i.status === 'running' && !liveOverlayClosed.has(i.id))
    if (running) {
      setLiveOverlayId(running.id)
      setLiveOverlayQuestion(running.question)
      // started_at, not created_at: the elapsed clock measures the RUN, and a
      // batch row's queue wait can be weeks.
      setLiveOverlayStartedAt(running.started_at || '')
    } else if (items.some(i => i.id === liveOverlayId && i.status === 'queued')) {
      // Put back into the queue, a row still carries the start of its abandoned attempt.
      setLiveOverlayStartedAt('')
    }
  }, [items, liveOverlayClosed, liveOverlayId])

  const handleCloseLive = useCallback(() => {
    if (liveOverlayId) {
      setLiveOverlayClosed(prev => new Set(prev).add(liveOverlayId))
    }
    setLiveOverlayId(null)
    setLiveOverlayQuestion('')
  }, [liveOverlayId])

  const handleWatchLive = useCallback((item: ResearchItem) => {
    setLiveOverlayClosed(prev => {
      const next = new Set(prev)
      next.delete(item.id)
      return next
    })
    setLiveOverlayId(item.id)
    setLiveOverlayQuestion(item.question)
    setLiveOverlayStartedAt(item.started_at || '')
  }, [])

  // Toggle specialist in manual mode
  const toggleSpecialist = useCallback((id: string) => {
    setExcludedSpecialists(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  // Toggle adapter
  const toggleAdapter = useCallback((key: string) => {
    setDisabledAdapters(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      storeDraft('disabled_adapters', Array.from(next))
      return next
    })
  }, [storeDraft])

  const topicLength = promptLength(question)
  const topicFits = topicLength >= TOPIC_MIN && topicLength <= PROMPT_MAX

  const activeItems = items.filter(i => i.status === 'queued' || i.status === 'running')
  const doneItems = items.filter(i => i.status !== 'queued' && i.status !== 'running')

  // Active running item that is not being watched (for the investigation banner)
  const runningItem = authUser ? items.find(i => i.status === 'running') : null
  const showInvestigatingBanner = !!(runningItem && !liveOverlayId)

  // Adapter group map for Stage 2 render
  const adaptersByGroup: Record<string, Array<[string, AdapterInfo]>> = {}
  if (adapterData) {
    for (const group of ADAPTER_GROUP_ORDER) {
      adaptersByGroup[group] = Object.entries(adapterData).filter(([, info]) => info.group === group)
    }
  }

  // Enabled adapter count for Stage 4 summary
  const totalAdapters = adapterData ? Object.keys(adapterData).length : 0
  const enabledAdapters = totalAdapters - disabledAdapters.size

  if (profile === 'loading' && !viewingId) return <AuthLoading />

  return (
    <div className="theo-page">
      <PageHeader currentPage="theo">
        <a href="/theo.html#research-library" className="page-header-title">Research</a>
      </PageHeader>
      <AiNoticeBanner message="Research paper text is AI-generated; images are from cited sources. Always verify claims with original sources." />

      {/* Public live view of the permanent researcher — no login required */}
      <LiveResearchPanel />

      {/* Investigating banner — shown when research is running and live overlay is closed */}
      {showInvestigatingBanner && (
        <button
          className="theo-investigating-banner"
          onClick={() => handleWatchLive(runningItem!)}
        >
          <span className="theo-heartbeat-leds">
            {[0, 1, 2].map(i => (
              <span key={i} className="theo-hb-led theo-hb-led--alive" style={{ animationDelay: `${i * 0.3}s` }} />
            ))}
          </span>
          <span style={{ fontFamily: 'var(--font-stamp)', letterSpacing: '1.5px', textTransform: 'uppercase' as const }}>INVESTIGATING</span>
          — Watch live
        </button>
      )}

      {/* Hero */}
      <div className="theo-hero">
        <div className="theo-avatar-row">
          <img src="/images/theo.png" alt="Theodore Furcade" className="theo-avatar" />
          <div>
            <h1 className="theo-title">Theodore Furcade</h1>
            <div className="theo-subtitle">Archaeological Research Agent</div>
          </div>
        </div>
        <div className="theo-quote">"Give me a question. I'll dig deep."</div>
      </div>

      {/* ═══════ LOGGED OUT VIEW ═══════ */}
      {profile === 'unavailable' && <div className="theo-empty" role="alert">Theo profile unavailable. Reload to try again.</div>}
      {profile === null && (
        <>
          {/* Login prompt */}
          <div className="theo-login-prompt">
            <div className="theo-login-prompt-title">Start your own research</div>
            <div className="theo-login-prompt-desc">
              Log in with Discord to submit questions to Theo, track your research, and publish findings to the community.
            </div>
            <a className="account-discord-btn" href={`${config.api.baseUrl}/auth/discord?return_to=${encodeURIComponent('/theo.html')}`} style={{ textDecoration: 'none' }}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                <path d="M20.317 4.37a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.36-.698.772-1.362 1.225-1.993a.076.076 0 0 0-.041-.107 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.12-.094.246-.194.373-.292a.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/>
              </svg>
              Continue with Discord
            </a>
          </div>
        </>
      )}

      {/* ═══════ LOGGED IN VIEW — Wizard ═══════ */}
      {authUser && (
        <>
          {draftError && <div className="theo-empty" role="alert">Draft storage unavailable. Check your question and sources before submitting.</div>}
          {/* Wizard Steps Indicator — 4 steps: Topic, Sources, Specialists, Launch */}
          <div className="theo-wizard-steps">
            <div className={`theo-step-dot ${wizardStep >= 1 ? 'active' : ''} ${wizardStep > 1 ? 'completed' : ''}`}>
              <span className="theo-step-num">
                {wizardStep > 1 ? (
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><polyline points="20 6 9 17 4 12"/></svg>
                ) : '1'}
              </span>
              <span className="theo-step-label">Topic</span>
            </div>
            <div className="theo-step-line" />
            <div className={`theo-step-dot ${wizardStep >= 2 ? 'active' : ''} ${wizardStep > 2 ? 'completed' : ''}`}>
              <span className="theo-step-num">
                {wizardStep > 2 ? (
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><polyline points="20 6 9 17 4 12"/></svg>
                ) : '2'}
              </span>
              <span className="theo-step-label">Sources</span>
            </div>
            <div className="theo-step-line" />
            <div className={`theo-step-dot ${wizardStep >= 3 ? 'active' : ''} ${wizardStep > 3 ? 'completed' : ''}`}>
              <span className="theo-step-num">
                {wizardStep > 3 ? (
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><polyline points="20 6 9 17 4 12"/></svg>
                ) : '3'}
              </span>
              <span className="theo-step-label">Specialists</span>
            </div>
            <div className="theo-step-line" />
            <div className={`theo-step-dot ${wizardStep >= 4 ? 'active' : ''}`}>
              <span className="theo-step-num">4</span>
              <span className="theo-step-label">Launch</span>
            </div>
          </div>

          {/* ═══════ STAGE 1: Topic + Scope ═══════ */}
          {wizardStep === 1 && (
            <div className="theo-form">
              {activeItems.length > 0 && (
                <div className="theo-auto-info" style={{ marginBottom: 12 }}>
                  Theo is currently working on a research task. Wait for it to finish before submitting a new one.
                </div>
              )}
              <TutorialHint step="1/5">
                Theo is an AI research agent. Write a focused question about archaeology, ancient history,
                or the ancient world. The more specific your question, the better the research — name sites,
                time periods, and what you want investigated.
              </TutorialHint>
              <div className="theo-input-wrap">
                <textarea
                  ref={inputRef}
                  className="theo-input"
                  placeholder="What should Theo investigate? Be specific — name sites, periods, cultures, and what you want to know. (min 200 characters)"
                  value={question}
                  onChange={e => editQuestion(e.target.value)}
                  rows={3}
                  disabled={activeItems.length > 0}
                  style={activeItems.length > 0 ? { opacity: 0.5 } : undefined}
                />
              </div>
              <div className="theo-input-counter-row">
                <span className={`theo-input-counter${topicFits ? ' met' : ''}`}>
                  {topicFits
                    ? `${topicLength} characters ✓`
                    : topicLength > PROMPT_MAX
                      ? `${topicLength} / ${PROMPT_MAX} max.`
                      : `${topicLength} / ${TOPIC_MIN} min.`}
                </span>
              </div>

              <button className="theo-tips-toggle" onClick={() => setShowTips(!showTips)}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>
                {showTips ? 'Hide tips' : 'Tips for better results'}
              </button>
              {showTips && (
                <div className="theo-tips-inline">
                  <ul className="theo-tips-list">
                    <li>Name specific sites, periods, and civilizations</li>
                    <li>Include the hypothesis you want investigated</li>
                    <li>Mention specific texts or sources if relevant</li>
                    <li>Ask about competing theories to get debate</li>
                  </ul>
                </div>
              )}

              {/* Relevance check */}
              <div className="theo-relevance-row">
                <button
                  className="theo-check-btn"
                  disabled={!topicFits || checkingRelevance || activeItems.length > 0}
                  onClick={handleCheckTopic}
                >
                  {checkingRelevance ? 'Checking...' : 'Check Topic'}
                </button>

                {topicAccepted && <div className="theo-relevance-result relevant">Topic accepted</div>}
                {(topic.status === 'rejected' || topic.status === 'failed') && (
                  <div className="theo-relevance-result irrelevant" role="alert">{topic.reason}</div>
                )}

                {topicAccepted && (
                  <button
                    className="theo-next-btn"
                    disabled={checkingDuplicates}
                    onClick={goToStep2}
                  >
                    {checkingDuplicates ? 'Checking...' : 'Next'}
                  </button>
                )}
              </div>

              {/* Inline duplicate results */}
              {topicAccepted && (
                <>
                  {checkingDuplicates && (
                    <div className="theo-auto-info" style={{ marginTop: 12 }}>
                      Scanning for similar research...
                    </div>
                  )}
                  {!checkingDuplicates && duplicateMatches === null && (
                    <div className="theo-auto-info" role="alert">Similar research search unavailable.</div>
                  )}
                  {duplicateMatches !== null && duplicateMatches.length > 0 && (
                    <div className="theo-inline-duplicates">
                      <div className="theo-inline-dup-header">
                        Similar research found — review before continuing
                      </div>
                      {duplicateMatches.map(match => (
                        <div key={match.paper_slug} className="theo-inline-dup-card">
                          <span className="theo-inline-dup-title">{match.paper_title}</span>
                          <span className="theo-inline-dup-meta">by {match.author_username}</span>
                          <span className="theo-badge theo-badge-similarity">
                            {Math.round(match.score * 100)}% similar
                          </span>
                          <button
                            className="theo-inline-dup-read"
                            onClick={() => handleReadDuplicateMatch(match.paper_slug)}
                          >
                            Read
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* ═══════ STAGE 2: Sources ═══════ */}
          {wizardStep === 2 && (
            <div className="theo-form">
              <div className="theo-stage-header">
                <button className="theo-back-btn" onClick={() => setWizardStep(1)}>Back</button>
                <span className="theo-stage-title">Sources</span>
              </div>

              <TutorialHint step="2/5">
                Theo searches academic databases, web sources, and Wikipedia automatically. You can
                optionally add YouTube videos or web articles as additional sources. The source adapters
                below control which databases are searched — the defaults work well for most topics.
              </TutorialHint>
              {/* YouTube Sources */}
              <div className="theo-video-section">
                <div className="theo-video-label">YouTube Sources <span style={{ opacity: 0.5, fontWeight: 400 }}>(optional)</span></div>
                <textarea
                  className="theo-video-input"
                  placeholder="Paste YouTube URLs here (max 5)"
                  value={videoInput}
                  disabled={videoIds.length >= 5}
                  rows={2}
                  onChange={e => {
                    const text = e.target.value
                    setVideoInput(text)
                  }}
                  onPaste={e => {
                    e.preventDefault()
                    const pasted = e.clipboardData.getData('text')
                    const parsed = parseYouTubeIds(pasted)
                    if (parsed.length > 0) {
                      setVideoIds(prev => {
                        const merged = [...prev]
                        for (const id of parsed) {
                          if (!merged.includes(id) && merged.length < 5) merged.push(id)
                        }
                        storeDraft('video_ids', merged)
                        return merged
                      })
                      setVideoInput('')
                    } else {
                      setVideoInput(pasted)
                    }
                  }}
                  onBlur={e => {
                    const text = e.target.value.trim()
                    if (!text) return
                    const parsed = parseYouTubeIds(text)
                    if (parsed.length > 0) {
                      setVideoIds(prev => {
                        const merged = [...prev]
                        for (const id of parsed) {
                          if (!merged.includes(id) && merged.length < 5) merged.push(id)
                        }
                        storeDraft('video_ids', merged)
                        return merged
                      })
                      setVideoInput('')
                    }
                  }}
                />
                {videoIds.length > 0 && (
                  <div className="theo-video-chips">
                    {videoIds.map(id => (
                      <span key={id} className="theo-video-chip">
                        {id}
                        <button
                          type="button"
                          className="theo-video-chip-remove"
                          onClick={() => {
                            setVideoIds(prev => {
                              const next = prev.filter(v => v !== id)
                              storeDraft('video_ids', next)
                              return next
                            })
                          }}
                          aria-label={"Remove video " + id}
                        >&#x2715;</button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {/* Web Article Sources */}
              <div className="theo-video-section">
                <div className="theo-video-label">Web Sources <span style={{ opacity: 0.5, fontWeight: 400 }}>(optional, max 10)</span></div>
                <textarea
                  className="theo-video-input"
                  placeholder="Paste article URLs here (research papers, blog posts, news articles)"
                  value={webUrlInput}
                  disabled={webUrls.length >= 10}
                  rows={2}
                  onChange={e => setWebUrlInput(e.target.value)}
                  onPaste={e => {
                    e.preventDefault()
                    const pasted = e.clipboardData.getData('text')
                    const parsed = parseWebUrls(pasted)
                    if (parsed.length > 0) {
                      setWebUrls(prev => {
                        const merged = [...prev]
                        for (const url of parsed) {
                          if (!merged.includes(url) && merged.length < 10) merged.push(url)
                        }
                        storeDraft('web_urls', merged)
                        return merged
                      })
                      setWebUrlInput('')
                    } else {
                      setWebUrlInput(pasted)
                    }
                  }}
                  onBlur={() => {
                    const text = webUrlInput.trim()
                    if (!text) return
                    const parsed = parseWebUrls(text)
                    if (parsed.length > 0) {
                      setWebUrls(prev => {
                        const merged = [...prev]
                        for (const url of parsed) {
                          if (!merged.includes(url) && merged.length < 10) merged.push(url)
                        }
                        storeDraft('web_urls', merged)
                        return merged
                      })
                      setWebUrlInput('')
                    }
                  }}
                />
                {webUrls.length > 0 && (
                  <div className="theo-video-chips">
                    {webUrls.map(url => {
                      // Show just the domain + path tail for readability
                      let label = url
                      try { label = new URL(url).hostname + new URL(url).pathname.slice(0, 30) } catch { /* keep full */ }
                      return (
                        <span key={url} className="theo-video-chip" title={url}>
                          {label.length > 40 ? label.slice(0, 37) + '...' : label}
                          <button
                            type="button"
                            className="theo-video-chip-remove"
                            onClick={() => {
                              setWebUrls(prev => {
                                const next = prev.filter(u => u !== url)
                                storeDraft('web_urls', next)
                                return next
                              })
                            }}
                            aria-label="Remove URL"
                          >&#x2715;</button>
                        </span>
                      )
                    })}
                  </div>
                )}
              </div>

              {/* Source Adapter Toggles */}
              <div className="theo-scope-section">
                <div className="theo-scope-label">Source Adapters</div>
                {adapterStatus === 'failed' && <div className="theo-auto-info" role="alert">Source adapters unavailable.</div>}
                {adapterStatus === 'loading' && (
                  <div className="theo-auto-info">Loading adapters...</div>
                )}
                {adapterData && (
                  <div className="theo-adapter-grid">
                    {ADAPTER_GROUP_ORDER.map(group => {
                      const entries = adaptersByGroup[group] || []
                      if (entries.length === 0) return null
                      return (
                        <div key={group} className="theo-adapter-group">
                          <div className="theo-adapter-group-label">{ADAPTER_GROUP_LABELS[group]}</div>
                          <div className="theo-adapter-cards">
                            {entries.map(([key, info]) => {
                              const isEnabled = !disabledAdapters.has(key)
                              return (
                                <div
                                  key={key}
                                  className={`theo-adapter-card ${isEnabled ? 'enabled' : 'disabled'}`}
                                  onClick={() => toggleAdapter(key)}
                                  role="checkbox"
                                  aria-checked={isEnabled}
                                  tabIndex={0}
                                  onKeyDown={e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggleAdapter(key) } }}
                                >
                                  {info.favicon ? (
                                    <img src={info.favicon} alt="" className="theo-adapter-favicon" />
                                  ) : key === 'ancientnerds_db' ? (
                                    <svg className="theo-adapter-favicon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>
                                  ) : key === 'ancientnerds_research' || key === 'film_facts' ? (
                                    <svg className="theo-adapter-favicon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
                                  ) : null}
                                  <span className="theo-adapter-label">{info.label}</span>
                                  <label className="theo-adapter-toggle" onClick={e => e.stopPropagation()}>
                                    <input
                                      type="checkbox"
                                      checked={isEnabled}
                                      onChange={() => toggleAdapter(key)}
                                      aria-label={`Toggle ${info.label}`}
                                    />
                                    <span className="theo-adapter-toggle-track" />
                                    <span className="theo-adapter-toggle-thumb" />
                                  </label>
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>

              <div className="theo-submit-row">
                <button className="theo-next-btn" onClick={goToStep3}>
                  Next
                </button>
              </div>
            </div>
          )}

          {/* ═══════ STAGE 3: Specialist Selection ═══════ */}
          {wizardStep === 3 && (
            <div className="theo-form">
              <div className="theo-stage-header">
                <button className="theo-back-btn" onClick={() => setWizardStep(2)}>Back</button>
                <span className="theo-stage-title">AI Specialist Panel</span>
              </div>

              <TutorialHint step="3/5">
                Each specialist is an AI persona with a unique analytical lens — they look at your
                question from different angles (field methods, dating, geology, etc.). Theo auto-selects
                the most relevant ones, but you can exclude any that don't fit your topic.
                Their analyses are debated and synthesized before the paper is written.
              </TutorialHint>
              <div className="theo-spec-notice">
                Theo auto-selects the specialists most relevant to your question.
                Deselect any you want to exclude.
              </div>

              <div className="theo-specialist-pool">
                {specialistStatus === 'failed' && <div className="theo-auto-info" role="alert">Specialists unavailable.</div>}
                {specialistStatus === 'loading' && <div className="theo-auto-info">Loading specialists...</div>}
                {specialistData && (Object.entries(specialistData) as [string, SpecialistInfo[]][]).map(([category, specs]) => (
                  <div key={category} className="theo-spec-category">
                    <div className="theo-spec-category-label">
                      {category} ({specs.length})
                    </div>
                    <div className="theo-spec-grid">
                      {specs.map(s => {
                        const excluded = excludedSpecialists.has(s.id)
                        return (
                          <button
                            key={s.id}
                            className={`theo-spec-card ${excluded ? 'excluded' : 'included'}`}
                            onClick={() => toggleSpecialist(s.id)}
                            data-tooltip={s.perspective}
                          >
                            {SPECIALIST_PFPS[s.id] ? (
                              <img src={`/data/specialists/${SPECIALIST_PFPS[s.id]}`} alt="" className="theo-spec-pfp" />
                            ) : (
                              <div className="theo-spec-pfp theo-spec-pfp-fallback">?</div>
                            )}
                            <span className="theo-spec-name">{s.name}</span>
                            <span className="theo-spec-title">{s.title}</span>
                          </button>
                          )
                        })}
                      </div>
                    </div>
                  ))}
              </div>

              <div className="theo-submit-row">
                <button className="theo-next-btn" onClick={() => setWizardStep(4)}>
                  Next
                </button>
              </div>
            </div>
          )}

          {/* ═══════ STAGE 4: Review + Launch ═══════ */}
          {wizardStep === 4 && (
            <div className="theo-form">
              <div className="theo-stage-header">
                <button className="theo-back-btn" onClick={() => setWizardStep(3)}>Back</button>
                <span className="theo-stage-title">Review & Launch</span>
              </div>

              <TutorialHint step="4/5">
                Review your research prompt below — you can still edit it. Once you launch, Theo will
                decompose your question into research angles, search sources, run specialist analyses,
                debate findings, and assemble a research dossier. You'll see live progress while it runs.
                Our team then turns the dossier into a paper.
              </TutorialHint>
              {/* Editable enriched research prompt */}
              <div className="theo-launch-section">
                <div className="theo-launch-label">
                  Research Prompt
                </div>
                <textarea
                  className="theo-input"
                  value={question}
                  onChange={e => editQuestion(e.target.value)}
                  rows={10}
                  disabled={activeItems.length > 0}
                  style={activeItems.length > 0 ? { opacity: 0.5 } : undefined}
                />
              </div>

              {/* Settings summary — each clickable to jump back */}
              <div className="theo-launch-settings">
                <div className="theo-launch-setting" onClick={() => setWizardStep(2)} role="button" tabIndex={0}>
                  <span className="theo-launch-setting-label">Sources</span>
                  <span className="theo-launch-setting-value">
                    {!adapterData ? 'Unavailable' : totalAdapters > 0 ? `${enabledAdapters}/${totalAdapters} adapters` : 'All'}
                    {videoIds.length > 0 && ` + ${videoIds.length} video${videoIds.length > 1 ? 's' : ''}`}
                  </span>
                  <span className="theo-launch-setting-edit">change</span>
                </div>
                <div className="theo-launch-setting" onClick={() => setWizardStep(3)} role="button" tabIndex={0}>
                  <span className="theo-launch-setting-label">Specialists</span>
                  <span className="theo-launch-setting-value">
                    {excludedSpecialists.size === 0
                      ? 'Auto (6+ will be selected based on topic)'
                      : `${excludedSpecialists.size} excluded`}
                  </span>
                  <span className="theo-launch-setting-edit">change</span>
                </div>
              </div>

              {!isValidPrompt(question) && (
                <div className="theo-auto-info" role="alert" style={{ marginTop: 12 }}>
                  The research prompt needs {PROMPT_MIN} to {PROMPT_MAX} characters.
                </div>
              )}
              <div className="theo-submit-row">
                <button
                  className="theo-submit-btn"
                  disabled={submitting || activeItems.length > 0 || !isValidPrompt(question)}
                  onClick={handleSubmit}
                >
                  {submitting ? 'Submitting...' : 'Start Research'}
                </button>
              </div>
            </div>
          )}

          {/* ═══════ Active Queue ═══════ */}
          {activeItems.length > 0 && (
            <div className="theo-list">
              <div className="theo-list-header">Active ({activeItems.length})</div>
              {activeItems.map(item => (
                <div
                  key={item.id}
                  className={`theo-card${item.status === 'running' ? ' theo-card--running' : ''}`}
                  onClick={item.status === 'running' ? () => handleWatchLive(item) : undefined}
                >
                  <div className="theo-card-top">
                    <TruncatedQuestion text={item.question} max={80} />
                    <div className="theo-card-badges">
                      {item.status === 'queued' && (
                        <span className="theo-badge theo-badge-status theo-badge-queued theo-badge-stacked">
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{flexShrink:0}}><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
                          {`#${activeItems.indexOf(item) + 1} Queued`}
                        </span>
                      )}
                      <button className="theo-btn-cancel theo-badge-stacked" onClick={(e) => { e.stopPropagation(); removeResearch(item.id, 'cancel') }}>Cancel</button>
                    </div>
                  </div>
                  {item.status === 'running' && (
                    <div className="theo-card-progress">
                      <NervLoadingBar compact sublabel="INVESTIGATING" />
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* ═══════ Completed Results ═══════ */}
          <div className="theo-list">
            <div className="theo-list-header" style={{ display: 'flex', alignItems: 'center' }}>
              <span>{doneItems.length > 0 ? `Results (${doneItems.length})` : 'Results'}</span>
              {doneItems.length > 0 && (
                <button
                  className="theo-new-research-btn"
                  onClick={() => {
                    setWizardStep(1)
                    setTimeout(() => inputRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 50)
                  }}
                >
                  + New
                </button>
              )}
            </div>
            {doneItems.length > 0 && doneItems.some(i => i.status === 'completed') && (
              <TutorialHint step="5/5">
                Your research is complete. Open a paper to read it, then scroll to the bottom and approve it.
                Approval is required before publishing — your name is attached as the reviewer, creating
                accountability for the research. After your first published paper, these tutorial hints
                will disappear.
              </TutorialHint>
            )}
            {listStatus === 'failed' && <div className="theo-empty" role="alert">Research results unavailable.</div>}
            {doneItems.length === 0 && listStatus === 'ready' ? (
              <div className="theo-empty">
                No research results yet. Submit a question above and Theo will investigate.
              </div>
            ) : (
              doneItems.map(item => (
                <div key={item.id} className="theo-card">
                  <div className="theo-card-top">
                    <TruncatedQuestion text={item.question} />
                    <span className={`theo-badge theo-badge-status theo-badge-${item.status}`}>
                      {item.status === 'completed' && <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{flexShrink:0}}><polyline points="20 6 9 17 4 12"/></svg>}
                      {item.status === 'failed' && <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{flexShrink:0}}><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>}
                      {item.status === 'cancelled' && <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{flexShrink:0}}><line x1="5" y1="12" x2="19" y2="12"/></svg>}
                      {researchStatusLabel(item.status)}
                    </span>
                    {item.is_public && (
                      <span className="theo-badge theo-badge-published">Published</span>
                    )}
                    <QualityBadge qualityScore={item.quality_score} />
                  </div>
                  <div className="theo-card-meta">
                    {item.duration_ms != null && <span>{formatDurationMs(item.duration_ms)}</span>}
                    {item.created_at && <span>{timeAgo(item.created_at)}</span>}
                  </div>
                  <div className="theo-card-actions">
                    {item.status === 'completed' && !item.approved_by && !item.is_public && (
                      <button className="theo-btn-view theo-btn-review" onClick={() => handleView(item.id, true)}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>Review</button>
                    )}
                    {item.status === 'completed' && (item.approved_by || item.is_public) && (
                      <button className="theo-btn-view" onClick={() => handleView(item.id)}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>Read</button>
                    )}
                    {item.status === 'failed' && (
                      <>
                        <button className="theo-btn-retry" onClick={() => handleRetry(item)}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>Retry</button>
                        {item.error_message && (
                          <span style={{ fontSize: 10, color: 'var(--status-error-soft)', marginLeft: 4 }}>
                            {item.error_message.substring(0, 80)}
                          </span>
                        )}
                      </>
                    )}
                    {item.status === 'completed' && authUser.has_researcher_role && !item.is_public && (
                      <button className="theo-btn-publish" onClick={() => changePublication(item.id, 'publish')}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>Publish</button>
                    )}
                    {item.status === 'completed' && item.is_public && (
                      <button className="theo-btn-unpublish" onClick={() => changePublication(item.id, 'unpublish')}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>Unpublish</button>
                    )}
                    {(item.status === 'completed' || item.status === 'failed' || item.status === 'cancelled') && (
                      <button className="theo-btn-delete" onClick={() => removeResearch(item.id, 'delete')}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>Delete</button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </>
      )}

      {/* ═══════ Public Research Library ═══════ */}
      <div id="research-library" className="theo-list theo-public-library">
        <div className="theo-list-header">
          {publicTotal != null && publicTotal > 0 ? `Public Research Library (${publicTotal})` : 'Public Research Library'}
        </div>
        {publicStatus === 'failed' && (
          <div className="theo-empty" role="alert">
            Public research unavailable. <button onClick={() => fetchPublicPapers()}>Retry</button>
          </div>
        )}
        {publicPapers.length === 0 && publicStatus === 'ready' ? (
          <div className="theo-empty">No published research yet.</div>
        ) : (
          <>
            <div className="theo-public-grid">
              {publicPapers.map(paper => (
                <PaperCard
                  key={paper.slug}
                  paper={{ title: paper.title, cover: paper.cover_url, description: paper.card_description }}
                  className={authUser?.username === paper.published_by ? 'theo-public-card--own' : undefined}
                  href={`/research/${paper.slug}`}
                  footer={
                    <>
                      <span className="theo-public-card-author">
                        {paper.author_avatar && (
                          <img src={paper.author_avatar} alt="" className="theo-author-avatar" />
                        )}
                        {paper.published_by}
                      </span>
                      <QualityBadge qualityScore={paper.quality_score} />
                      <span className="theo-public-card-date">{timeAgo(paper.published_at)}</span>
                      <button
                        className="theo-public-card-share"
                        aria-label="Copy link"
                        onClick={async (e) => {
                          e.preventDefault()
                          e.stopPropagation()
                          if (await copyText(`${window.location.origin}/research/${paper.slug}`)) {
                            setToast({ msg: 'Link copied!', type: 'ok' })
                          }
                        }}
                        title="Copy link"
                      >
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
                      </button>
                    </>
                  }
                />
              ))}
            </div>
            {publicTotal != null && publicPapers.length < publicTotal && (
              <div className="theo-load-more-row">
                <button
                  className="theo-load-more-btn"
                  disabled={loadingPublic}
                  onClick={() => fetchPublicPapers(publicPapers.length)}
                >
                  {loadingPublic ? 'Loading...' : 'Load more'}
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Report Overlay — personal research */}
      {viewingId && viewingData?.result && (
        <Suspense fallback={null}>
          <TheoReportOverlay
            question={viewingData.question}
            result={viewingData.result}
            pipelineTrace={viewingData.pipeline_trace}
            durationMs={viewingData.duration_ms}
            sitesFound={viewingData.sites_found}
            toolsUsed={viewingData.tools_used}
            onClose={handleCloseReport}
            isOwner={true}
            requestId={viewingId}
            initialEditing={viewingStartEditing}
            isPublic={viewingData.is_public}
            publicSlug={viewingData.slug ?? undefined}
            onReportChange={handleReportChange}
          />
        </Suspense>
      )}

      {/* Report Overlay — public paper */}
      {publicReportData && (
        <Suspense fallback={null}>
          <TheoReportOverlay
            question={publicReportData.question}
            result={publicReportData.result}
            pipelineTrace={null}
            durationMs={publicReportData.duration_ms}
            sitesFound={publicReportData.sites_found}
            toolsUsed={publicReportData.tools_used}
            onClose={handleCloseReport}
            isOwner={false}
            publicSlug={publicReportData.slug}
          />
        </Suspense>
      )}

      {/* Live Research Overlay */}
      {liveOverlayId && (
        <Suspense fallback={null}>
          <TheoResearchLive
            // One view per attempt: a retried run starts a new event stream.
            key={`${liveOverlayId} ${liveOverlayStartedAt}`}
            requestId={liveOverlayId}
            question={liveOverlayQuestion}
            startedAt={liveOverlayStartedAt}
            onClose={handleCloseLive}
          />
        </Suspense>
      )}

      {/* Toast notifications */}
      {toast && (
        <div className={`theo-toast theo-toast-${toast.type}`}>
          {toast.msg}
        </div>
      )}
    </div>
  )
}
