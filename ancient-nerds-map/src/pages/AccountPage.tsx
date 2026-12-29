/**
 * AccountPage — User hub with Discord profile, card collection, deck builder.
 * Accessed via /account.html (separate Vite entry point).
 *
 * AuthProvider handles the OAuth handoff cookie and validates the session.
 */

import { useEffect, useState, useReducer, useRef } from 'react'
import { config } from '../config'
import { useAuth } from '../contexts/AuthContext'
import { getCountryFlatFlagUrl } from '../utils/countryFlags'
import { apiFetch } from '../utils/cardApi'
import type { PlayerStats, CardData, AchievementData, EmpireCardData } from '../types/cards'
import { RARITY_TIERS } from '../constants/rarity'
import AchievementToast, { handleAchievementResponse } from '../components/AchievementToast'
import { EmpireCard } from '../components/cards/GameCard'
import CollectionBrowser from '../components/cards/CollectionBrowser'
import DeckBuilder from '../components/cards/DeckBuilder'
import PageHeader from '../components/layout/PageHeader'
import '../styles/account.css'
import { discordCtaUrl } from '../constants/brand'
import { reportLyraLoginAborted } from '../analytics/loginFunnel'

interface UsageEntry {
  input_tokens: number
  output_tokens: number
  voyage_tokens: number
  web_search_requests: number
  credits_used: number
  created_at: string
}

interface GrantEntry {
  amount: number
  reason: string
  grant_period: string | null
  created_at: string
}

interface CreditHistory {
  credits: number
  is_unlimited: boolean
  usage: UsageEntry[]
  grants: GrantEntry[]
}

type Load<T> = { status: 'loading' | 'failed'; data?: never } | { status: 'ready'; data: T }

/** A new query or refresh supersedes the previous read, including a late JSON body. */
function useAccountData<T>(path: string, token: string | null, valid: (data: T) => boolean, delay = 0) {
  const [state, setState] = useState<Load<T>>({ status: 'loading' })
  const [revision, refresh] = useReducer((n: number) => n + 1, 0)
  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    const { signal } = controller
    setState({ status: 'loading' })
    const load = () => {
      apiFetch<T>(path, token, { signal }).then(data => {
        if (signal.aborted) return
        setState(valid(data) ? { status: 'ready', data } : { status: 'failed' })
      }).catch(() => {
        if (!signal.aborted) setState({ status: 'failed' })
      })
    }
    const timer = delay ? setTimeout(load, delay) : undefined
    if (!delay) load()
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [path, token, valid, delay, revision])
  return { ...state, refresh, setState }
}

const validBalance = (credits: number, unlimited: boolean) => Number.isSafeInteger(credits) && typeof unlimited === 'boolean'
const validCredits = (data: CreditHistory) => validBalance(data.credits, data.is_unlimited)
  && Array.isArray(data.usage) && Array.isArray(data.grants)
const validStats = (data: PlayerStats) => Number.isInteger(data.total_cards)
  && typeof data.has_claimed_starter === 'boolean'
const validEmpires = (data: { empires: EmpireCardData[] }) => Array.isArray(data.empires)
const validAchievements = (data: { achievements: AchievementData[] }) => Array.isArray(data.achievements)

interface AdminUser {
  id: string
  username: string
  avatar_url: string | null
  credits: number
  is_unlimited: boolean
  is_founder: boolean
  is_og_nerd: boolean
  roles: string[]
  last_login: string | null
}

interface InteractionSite {
  id: string
  name: string
  country: string | null
  site_type: string | null
  thumbnail_url: string | null
  lat: number
  lon: number
  liked_at?: string
  bookmarked_at?: string
}

type CreditAction = 'add' | 'set' | 'remove' | 'set_unlimited'

type BulkPreview = { status: 'idle' | 'loading' | 'failed' }
  | { status: 'ready' | 'applying'; role: string; amount: number; count: number }

const DEFAULT_CREDIT_AMOUNT = '100'
const validCount = (n: number) => Number.isSafeInteger(n) && n >= 0

function readCreditAmount(raw: string): number | null {
  const amount = Number(raw)
  return raw !== '' && validCount(amount) ? amount : null
}

const validUsers = (data: { users: AdminUser[] }) => Array.isArray(data.users)

interface ActionOption {
  value: CreditAction
  label: string
  desc: string
  color: string
}

const CREDIT_ACTIONS: ActionOption[] = [
  { value: 'add', label: 'Add', desc: 'Add credits to balance', color: '#22c55e' },
  { value: 'set', label: 'Set to', desc: 'Set balance to exact amount', color: '#3b82f6' },
  { value: 'remove', label: 'Remove', desc: 'Subtract credits from balance', color: '#ef4444' },
]

function ActionDropdown({ value, onChange }: {
  value: CreditAction
  onChange: (v: CreditAction) => void
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const selected = CREDIT_ACTIONS.find(a => a.value === value)!

  useEffect(() => {
    if (!open) return
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  return (
    <div className="action-dropdown" ref={ref}>
      <button
        className="action-dropdown-trigger"
        onClick={() => setOpen(!open)}
        style={{ borderColor: open ? selected.color : undefined }}
      >
        <span className="action-dropdown-dot" style={{ background: selected.color }} />
        <span className="action-dropdown-label">{selected.label}</span>
        <span className="action-dropdown-arrow">{open ? '\u25B4' : '\u25BE'}</span>
      </button>
      {open && (
        <div className="action-dropdown-panel">
          {CREDIT_ACTIONS.map(opt => (
            <button
              key={opt.value}
              className={`action-dropdown-item ${opt.value === value ? 'active' : ''}`}
              onClick={() => { onChange(opt.value); setOpen(false) }}
            >
              <span className="action-dropdown-dot" style={{ background: opt.color }} />
              <div className="action-dropdown-item-text">
                <span className="action-dropdown-item-label">{opt.label}</span>
                <span className="action-dropdown-item-desc">{opt.desc}</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

const REASON_LABELS: Record<string, string> = {
  og_nerd_role: 'OG Nerd Role',
  founder_role: 'Founder Role',
  founder_grant: 'Founder Grant',
  unlimited_set: 'Unlimited Enabled',
  unlimited_removed: 'Unlimited Removed',
  monthly_patron_explorer: 'Explorer (Monthly)',
  monthly_patron_archaeologist: 'Pathfinder (Monthly)',
  monthly_patron_scholar: 'Scholar (Monthly)',
  team_role: 'Team Role',
  researcher_role: 'Researcher Role',
  adeptus_major_role: 'Adeptus Major Role',
  adeptus_minor_role: 'Adeptus Minor Role',
  initiate_role: 'Initiate Role',
  adept_role: 'Adept Role',
  neophyte_role: 'Neophyte Role',
  ancient_nerds_role: 'Ancient Nerds Role',
  bulk_role_grant: 'Bulk Role Grant',
}

// Discord role ID -> display info for profile badges (glass style: colored text on translucent bg)
const ROLE_DISPLAY: Record<string, { name: string; color: string }> = {
  '933105341292486707': { name: 'Founder', color: '#00ff2e' },
  '972439407086944266': { name: 'OG Nerd', color: '#f86600' },
  '933104896310378546': { name: 'Team', color: '#00ffa5' },
  '933105424264220815': { name: 'Researcher', color: '#2ecc71' },
  '1083087065010417775': { name: 'Adeptus Major', color: '#ffb500' },
  '1083088517510484009': { name: 'Adeptus Minor', color: '#ffe400' },
  '1083088899494129695': { name: 'Initiate', color: '#e0c32b' },
  '1083088426074640466': { name: 'Adept', color: '#eee247' },
  '1083088078379417630': { name: 'Neophyte', color: '#f1dd80' },
  '968574705760100392': { name: 'Ancient Nerds', color: '#db2424' },
  '1083785196861657198': { name: 'Explorer', color: '#c34586' },
  '1083785565398380544': { name: 'Pathfinder', color: '#9553ff' },
  '1083785826586075278': { name: 'Scholar', color: '#00b0fc' },
}

// Short labels for admin badge display
const ROLE_SHORT: Record<string, string> = {
  '933105341292486707': 'F',
  '972439407086944266': 'OG',
  '933104896310378546': 'TM',
  '933105424264220815': 'RS',
  '1083087065010417775': 'A+',
  '1083088517510484009': 'A-',
  '1083088899494129695': 'IN',
  '1083088426074640466': 'AD',
  '1083088078379417630': 'NP',
  '968574705760100392': 'AN',
  '1083785196861657198': 'EX',
  '1083785565398380544': 'PF',
  '1083785826586075278': 'SC',
}

const MEE6_URL = 'https://mee6.xyz/m/932330696956063765'

type AccountTab = 'profile' | 'likes' | 'bookmarks' | 'achievements' | 'collection' | 'deckbuilder' | 'admin'

const TAB_LABELS: Record<AccountTab, string> = {
  profile: 'Profile',
  likes: 'Likes',
  bookmarks: 'Bookmarks',
  achievements: 'Achievements',
  collection: 'Collection',
  deckbuilder: 'Deckbuilder',
  admin: 'Admin',
}

function getTabFromHash(): AccountTab {
  const hash = window.location.hash.replace('#', '')
  // Back-compat: old #empires → collection, old #decks → deckbuilder
  if (hash === 'empires') return 'collection'
  if (hash === 'decks') return 'deckbuilder'
  if (hash && hash in TAB_LABELS) return hash as AccountTab
  return 'profile'
}

// ---------------------------------------------------------------------------
// Empire Collection Tab
// ---------------------------------------------------------------------------
function EmpireCollectionTab({ token }: { token: string | null }) {
  const result = useAccountData('/cards/empires', token, validEmpires)
  if (result.status === 'failed') return <div role="alert">Could not load your empire cards.</div>
  if (!result.data) return <div className="cards-loading">Loading empire cards...</div>
  const { empires } = result.data
  if (empires.length === 0) {
    return (
      <div className="deck-empty">
        No empire cards yet! Complete expeditions to earn them.
      </div>
    )
  }

  return (
    <div className="empire-collection">
      <div className="empire-grid">
        {empires.map(e => (
          <EmpireCard
            key={e.empire_id}
            empire={{
              name: e.name,
              region: e.region,
              thematicStat: e.thematic_stat,
              desc: e.description,
              acquiredVia: e.acquired_via ?? undefined,
            }}
          />
        ))}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Achievement Categories
// ---------------------------------------------------------------------------

const ACHIEVEMENT_CATEGORIES = [
  { id: 'all', label: 'All', icon: '' },
  { id: 'explorer', label: 'Explorer', icon: '\u{1F30D}' },
  { id: 'scholar', label: 'Scholar', icon: '\u{1F4DA}' },
  { id: 'collector', label: 'Collector', icon: '\u{1F0CF}' },
  { id: 'warrior', label: 'Warrior', icon: '\u2694\ufe0f' },
  { id: 'archaeologist', label: 'Archaeologist', icon: '\u26cf\ufe0f' },
  { id: 'historian', label: 'Historian', icon: '\u{1F4DC}' },
  { id: 'expeditioner', label: 'Expeditioner', icon: '\u{1F9ED}' },
  { id: 'patron', label: 'Loyalty', icon: '\u{1F451}' },
  { id: 'cartographer', label: 'Cartographer', icon: '\u{1F5FA}' },
  { id: 'curator', label: 'Curator', icon: '\u2764\ufe0f' },
]

const TIER_BADGE: Record<string, { label: string; color: string }> = {
  bronze: { label: 'Bronze', color: '#cd7f32' },
  silver: { label: 'Silver', color: '#c0c0c0' },
  gold: { label: 'Gold', color: '#ffd700' },
  platinum: { label: 'Platinum', color: '#e5e4e2' },
}

function AchievementsTab({
  achievements, filter, setFilter, onClaim, claimingId,
}: {
  achievements: AchievementData[]
  filter: string
  setFilter: (f: string) => void
  onClaim: (id: string) => void
  claimingId: string | null
}) {
  const filtered = filter === 'all'
    ? achievements
    : achievements.filter(a => a.category === filter)

  const totalUnlocked = achievements.filter(a => a.unlocked).length
  const totalUnclaimed = achievements.filter(a => a.unlocked && !a.claimed).length

  return (
    <div className="achievements-tab">
      {/* Progress bar */}
      <div className="achievements-progress">
        <div className="achievements-progress-bar">
          <div
            className="achievements-progress-fill"
            style={{ width: `${(totalUnlocked / Math.max(achievements.length, 1)) * 100}%` }}
          />
        </div>
        <div className="achievements-progress-text">
          <span>{totalUnlocked}/{achievements.length} unlocked</span>
          {totalUnclaimed > 0 && (
            <span className="achievements-unclaimed-badge">{totalUnclaimed} unclaimed</span>
          )}
        </div>
      </div>

      {/* Category filter */}
      <div className="achievements-categories">
        {ACHIEVEMENT_CATEGORIES.map(cat => {
          const count = cat.id === 'all'
            ? achievements.length
            : achievements.filter(a => a.category === cat.id).length
          const unlocked = cat.id === 'all'
            ? totalUnlocked
            : achievements.filter(a => a.category === cat.id && a.unlocked).length
          return (
            <button
              key={cat.id}
              className={`achievements-category-btn ${filter === cat.id ? 'active' : ''}`}
              onClick={() => setFilter(cat.id)}
            >
              {cat.icon && <span className="achievements-category-icon">{cat.icon}</span>}
              <span>{cat.label}</span>
              <span className="achievements-category-count">{unlocked}/{count}</span>
            </button>
          )
        })}
      </div>

      {/* Achievement grid */}
      <div className="achievements-grid">
        {filtered.map(a => {
          const tier = TIER_BADGE[a.tier] || TIER_BADGE.bronze
          const isLocked = !a.unlocked
          const canClaim = a.unlocked && !a.claimed
          return (
            <div
              key={a.id}
              className={`achievement-card ${isLocked ? 'locked' : ''} ${canClaim ? 'claimable' : ''} ${a.claimed ? 'claimed' : ''}`}
            >
              <div className="achievement-card-header">
                <span className="achievement-icon">{a.icon}</span>
                <span className="achievement-tier-badge" style={{ background: tier.color }}>
                  {tier.label}
                </span>
              </div>
              <div className="achievement-card-body">
                <div className="achievement-name">{a.name}</div>
                <div className="achievement-desc">{a.description}</div>
              </div>
              <div className="achievement-rewards">
                {a.reward_credits > 0 && (
                  <span className="achievement-reward-tag">{a.reward_credits} cr</span>
                )}
                {a.reward_xp > 0 && (
                  <span className="achievement-reward-tag">{a.reward_xp} xp</span>
                )}
                {a.reward_card_tier && a.reward_card_count > 0 && (
                  <span className="achievement-reward-tag">
                    {a.reward_card_count}x {RARITY_TIERS[a.reward_card_tier]?.name ?? 'Card'}
                  </span>
                )}
              </div>
              {canClaim && (
                <button
                  className="achievement-claim-btn"
                  onClick={() => onClaim(a.id)}
                  disabled={claimingId === a.id}
                >
                  {claimingId === a.id ? 'Claiming...' : 'Claim'}
                </button>
              )}
              {a.claimed && (
                <div className="achievement-claimed-badge">Claimed</div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}


export default function AccountPage() {
  const auth = useAuth()
  const { user, isLoggedIn, isLoading, logout } = auth
  const token = isLoggedIn ? auth.token : null
  const [requestedTab, setTab] = useState<AccountTab>(getTabFromHash)
  const visibleTabs = (Object.keys(TAB_LABELS) as AccountTab[]).filter(t => t !== 'admin' || user?.is_founder)
  const tab = visibleTabs.includes(requestedTab) ? requestedTab : 'profile'
  const credits = useAccountData('/auth/credits', token, validCredits)
  const usage = credits.data?.usage
  const grants = credits.data?.grants
  const [error, setError] = useState<string | null>(null)
  const [grantsExpanded, setGrantsExpanded] = useState(false)
  const [usageExpanded, setUsageExpanded] = useState(false)

  // Player stats (card game). actionResult is shared by both claim buttons —
  // a starter claim that fails must say so, not vanish into the console.
  const stats = useAccountData('/cards/player-stats', token, validStats)
  const playerStats = stats.data
  const [claimingDaily, setClaimingDaily] = useState(false)
  const [actionResult, setActionResult] = useState<string | null>(null)
  const [claimingStarter, setClaimingStarter] = useState(false)

  const likes = useAccountData<InteractionSite[]>('/interactions/me/likes', token, Array.isArray)
  const bookmarks = useAccountData<InteractionSite[]>('/interactions/me/bookmarks', token, Array.isArray)
  const sites = tab === 'likes' ? likes : bookmarks

  const [openedAchievements, setOpenedAchievements] = useState(tab === 'achievements')
  const achievementToken = openedAchievements ? token : null
  const achievements = useAccountData('/cards/achievements', achievementToken, validAchievements)
  const { refresh: refreshAchievements } = achievements
  const unclaimed = achievements.data?.achievements.filter(a => a.unlocked && !a.claimed).length
  const [achievementFilter, setAchievementFilter] = useState<string>('all')
  const [checkFailed, setCheckFailed] = useState(false)
  const [claimError, setClaimError] = useState<string | null>(null)
  const [claimingAchievement, setClaimingAchievement] = useState<string | null>(null)

  // A selection always refers to the current query's row. A late credit
  // response for Alice must never replace Bob's balance or unlimited flag.
  const [filters, setFilters] = useState({ query: '', roles: new Set<string>(), delay: 0 })
  const params = new URLSearchParams()
  if (filters.query) params.set('q', filters.query)
  if (filters.roles.size) params.set('role', [...filters.roles].join(','))
  const usersPath = '/auth/admin/users' + (params.size ? '?' + params : '')
  const admin = useAccountData(usersPath, user?.is_founder ? token : null, validUsers, filters.delay)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const selectedUser = admin.data?.users.find(u => u.id === selectedId)
  const [creditAction, setCreditAction] = useState<CreditAction>('add')
  const [creditInput, setCreditInput] = useState(DEFAULT_CREDIT_AMOUNT)
  const creditAmount = readCreditAmount(creditInput)
  const [adjusting, setAdjusting] = useState(false)
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string } | null>(null)
  const [bulkExpanded, setBulkExpanded] = useState(false)
  const [bulkRole, setBulkRole] = useState('')
  const [bulkInput, setBulkInput] = useState(DEFAULT_CREDIT_AMOUNT)
  const bulkAmount = readCreditAmount(bulkInput)
  const [bulk, setBulk] = useState<BulkPreview>({ status: 'idle' })
  const applying = bulk.status === 'applying'
  const writing = adjusting || applying
  const canPreview = bulkRole !== '' && bulkAmount !== null && bulkAmount > 0

  // Hash-based tab routing
  const changeTab = (t: AccountTab) => {
    setTab(t)
    window.history.replaceState(null, '', `#${t}`)
  }

  useEffect(() => {
    const onHash = () => setTab(getTabFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  // Handle OAuth error callback
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const urlError = params.get('error')

    if (urlError) {
      // A login that started at the Lyra gate comes back here instead of the
      // page that sent the visitor away: report the funnel's dead end and
      // consume the marker (analytics/loginFunnel.ts).
      reportLyraLoginAborted(urlError)
      if (urlError === 'not_in_guild') {
        setError('guild_required')
      } else {
        setError(`Login failed: ${urlError.replace(/_/g, ' ')}`)
      }
      window.history.replaceState({}, '', '/account.html')
    }
  }, [])

  useEffect(() => {
    if (tab === 'achievements') setOpenedAchievements(true)
  }, [tab])

  // The retroactive check is a separate POST. Only a new unlock needs
  // another list read, which supersedes a still-pending initial response.
  useEffect(() => {
    if (!achievementToken) return
    const controller = new AbortController()
    const { signal } = controller
    apiFetch<{ achievements_unlocked: unknown[] }>(
      '/cards/achievements/check', achievementToken, { method: 'POST', signal },
    ).then(res => {
      if (!signal.aborted && res.achievements_unlocked.length > 0) refreshAchievements()
    }).catch(() => {
      if (!signal.aborted) setCheckFailed(true)
    })
    return () => controller.abort()
  }, [achievementToken, refreshAchievements])

  const claimAchievement = async (achievementId: string) => {
    if (!token || claimingAchievement) return
    setClaimingAchievement(achievementId)
    setClaimError(null)
    try {
      await apiFetch<{ credits: number; xp: number; cards: CardData[] | null; credits_remaining: number }>(
        `/cards/achievements/${achievementId}/claim`, token, { method: 'POST' }
      )
      refreshAchievements()
      stats.refresh()
      credits.refresh()
    } catch (e) {
      setClaimError(e instanceof Error ? `Could not claim achievement: ${e.message}` : 'Could not claim achievement.')
    } finally {
      setClaimingAchievement(null)
    }
  }

  // Daily reward
  const claimDaily = async () => {
    if (!token) return
    setClaimingDaily(true)
    setActionResult(null)
    try {
      const data = await apiFetch<{
        credits: number
        card: CardData | null
        daily_streak: number
        streak_reward: { type: string; value: string; streak: number } | null
      }>('/cards/daily', token, { method: 'POST' })
      const parts = [`+${data.credits} credits`]
      if (data.card) parts.push(`Card: ${data.card.name}`)
      parts.push(`Streak: ${data.daily_streak} days`)
      if (data.streak_reward) {
        const r = data.streak_reward
        if (r.type === 'credits') parts.push(`Streak bonus: +${r.value} credits!`)
        else if (r.type === 'pack') parts.push(`Streak bonus: ${r.value.charAt(0).toUpperCase() + r.value.slice(1)} Pack!`)
      }
      setActionResult(parts.join(' | '))
      // SAFETY: the /cards/daily JSON as typed above; the helper reads its
      // optional `achievements_unlocked` field and stays silent without it. No
      // cast needed — an inline object type is assignable to Record<string, unknown>.
      handleAchievementResponse(data)
      stats.refresh()
      credits.refresh()
      if (openedAchievements) refreshAchievements()
    } catch (e) {
      setActionResult(e instanceof Error ? e.message : 'Failed')
    } finally {
      setClaimingDaily(false)
    }
  }

  // Starter deck
  const claimStarter = async () => {
    if (!token) return
    setClaimingStarter(true)
    setActionResult(null)
    try {
      const starterData = await apiFetch<{ cards: CardData[]; count: number }>(
        '/cards/starter', token, { method: 'POST' }
      )
      // SAFETY: the /cards/starter JSON as typed above; the helper reads its
      // optional `achievements_unlocked` field and stays silent without it. No
      // cast needed — an inline object type is assignable to Record<string, unknown>.
      handleAchievementResponse(starterData)
      stats.refresh()
      if (openedAchievements) refreshAchievements()
      if (starterData.count === 0) {
        // An empty deck means no card has computed stats yet. Switching to a
        // blank Collection tab would read as "the button does nothing".
        setActionResult('No starter cards available — the card pool has no stats yet.')
        return
      }
      setActionResult(`Starter deck claimed: ${starterData.count} cards`)
      changeTab('collection')
    } catch (e) {
      setActionResult(e instanceof Error ? e.message : 'Starter claim failed')
    } finally {
      setClaimingStarter(false)
    }
  }

  const toggleRoleFilter = (roleId: string) => {
    const roles = new Set(filters.roles)
    if (roles.has(roleId)) roles.delete(roleId)
    else roles.add(roleId)
    setFilters({ ...filters, roles, delay: 150 })
  }

  const fetchBulkPreview = async () => {
    if (!token || !canPreview || writing || bulk.status === 'loading') return
    const pending = { status: 'loading' } as const
    setBulk(pending)
    setNotice(null)
    try {
      const { count } = await apiFetch<{ count: number }>(
        `/auth/admin/users/count-by-role?role_id=${encodeURIComponent(bulkRole)}`, token,
      )
      if (!validCount(count)) throw new Error('Invalid recipient count')
      // Editing either input discards this request, even if the user later
      // changes back to the original values and requests a new preview.
      setBulk(current => current === pending
        ? { status: 'ready', role: bulkRole, amount: bulkAmount, count }
        : current)
    } catch {
      setBulk(current => current === pending ? { status: 'failed' } : current)
    }
  }

  const applyBulkGrant = async () => {
    if (!token || writing || bulk.status !== 'ready' || bulk.count === 0) return
    setBulk({ ...bulk, status: 'applying' })
    setNotice(null)
    try {
      const { affected } = await apiFetch<{ affected: number }>('/auth/admin/credits/bulk', token, {
        method: 'POST',
        body: JSON.stringify({ role_id: bulk.role, amount: bulk.amount }),
      })
      admin.refresh()
      if (user?.roles.includes(bulk.role)) credits.refresh()
      if (!validCount(affected)) throw new Error('Could not confirm the bulk grant. Check balances before retrying.')
      const roleName = ROLE_DISPLAY[bulk.role].name
      setNotice({ kind: 'success', text: `Bulk grant completed for ${affected} ${roleName} users` })
    } catch (e) {
      setNotice({ kind: 'error', text: e instanceof Error ? e.message : 'Bulk grant failed' })
    } finally {
      setBulk({ status: 'idle' })
    }
  }

  const handleCreditAdjust = async (action: CreditAction, amount: number | null) => {
    if (!token || !selectedUser || writing || amount === null) return
    setAdjusting(true)
    setNotice(null)
    try {
      const { new_credits, is_unlimited } = await apiFetch<{ new_credits: number; is_unlimited: boolean }>(
        '/auth/admin/credits', token, {
          method: 'POST',
          body: JSON.stringify({ user_id: selectedUser.id, action, amount }),
        },
      )
      if (selectedUser.id === user?.id) credits.refresh()
      if (!validBalance(new_credits, is_unlimited)) {
        admin.refresh()
        throw new Error('Could not confirm the credit adjustment. Check the balance before retrying.')
      }
      // The server can cap a grant or limit a removal to the available balance.
      const creditsDisplay = is_unlimited ? '\u221E' : new_credits.toLocaleString()
      setNotice({
        kind: 'success',
        text: `${selectedUser.username}: credits updated \u2192 now ${creditsDisplay}`,
      })
      admin.setState(current => current.data ? {
        status: 'ready',
        data: { users: current.data.users.map(u =>
          u.id === selectedUser.id ? { ...u, credits: new_credits, is_unlimited } : u,
        ) },
      } : current)
    } catch (e) {
      setNotice({ kind: 'error', text: e instanceof Error ? e.message : 'Failed to adjust credits' })
    } finally {
      setAdjusting(false)
    }
  }

  const handleSignIn = () => {
    window.location.href = `${config.api.baseUrl}/auth/discord?return_to=${encodeURIComponent('/account.html')}`
  }

  // Wide tabs need more horizontal space
  const isWideTab = tab === 'collection' || tab === 'deckbuilder' || tab === 'achievements'

  if (isLoading) {
    return (
      <div className="account-page">
        <PageHeader currentPage="account">
          <span className="page-header-title">Account</span>
        </PageHeader>
        <div className="account-loading">Loading...</div>
      </div>
    )
  }

  return (
    <div className="account-page">
      <AchievementToast />
      <PageHeader currentPage="account">
        <span className="page-header-title">Account</span>
      </PageHeader>

      <div className={`account-content ${isWideTab ? 'account-content-wide' : ''}`}>
        {error === 'guild_required' ? (
          <div className="account-error">
            You need to join our Discord server to sign in.{' '}
            <a href={discordCtaUrl('account')} target="_blank" rel="noopener noreferrer"
               style={{ color: '#7289da', textDecoration: 'underline' }}>
              Join Discord
            </a>
          </div>
        ) : error ? (
          <div className="account-error">{error}</div>
        ) : null}

        {!isLoggedIn ? (
          <div className="account-signin-container">
            <img src="/lyra.webp" alt="Lyra" className="account-lyra-avatar" />
            <h2 className="account-signin-title">Sign in to Ancient Nerds</h2>
            <p className="account-signin-desc">
              Connect your Discord account to access Lyra and track your credits.
            </p>
            <button className="account-discord-btn" onClick={handleSignIn}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                <path d="M20.317 4.37a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.36-.698.772-1.362 1.225-1.993a.076.076 0 0 0-.041-.107 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.12-.094.246-.194.373-.292a.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/>
              </svg>
              Continue with Discord
            </button>
          </div>
        ) : (
          <div className="account-profile">
            {/* Tab navigation */}
            <nav className="account-tabs">
              {visibleTabs.map(t => (
                <button
                  key={t}
                  className={`account-tab ${tab === t ? 'active' : ''}`}
                  onClick={() => changeTab(t)}
                >
                  {TAB_LABELS[t]}
                  {t === 'likes' && !!likes.data?.length && (
                    <span className="account-tab-count">{likes.data.length}</span>
                  )}
                  {t === 'bookmarks' && !!bookmarks.data?.length && (
                    <span className="account-tab-count">{bookmarks.data.length}</span>
                  )}
                  {t === 'achievements' && !!unclaimed && (
                    <span className="account-tab-count account-tab-count-alert">
                      {unclaimed}
                    </span>
                  )}
                </button>
              ))}
            </nav>

            {/* ============ PROFILE TAB ============ */}
            {tab === 'profile' && (
              <>
                {/* Profile card */}
                <div className="account-card">
                  <div className="account-card-header">
                    {user?.avatar_url ? (
                      <img src={user.avatar_url} alt={user.username} className="account-avatar" />
                    ) : (
                      <div className="account-avatar-placeholder">
                        {user?.username?.charAt(0)?.toUpperCase() || '?'}
                      </div>
                    )}
                    <div className="account-card-info">
                      <h2 className="account-username">{user?.username}</h2>
                      <div className="account-badges">
                        {user?.roles?.map(roleId => {
                          const info = ROLE_DISPLAY[roleId]
                          if (!info) return null
                          return (
                            <span key={roleId} className="account-badge" style={{
                              background: `${info.color}1F`,
                              color: info.color,
                              border: `1px solid ${info.color}40`,
                            }}>
                              {info.name}
                            </span>
                          )
                        })}
                      </div>
                    </div>
                  </div>

                  {/* Credits + XP side by side */}
                  <div className="account-stats-row">
                    <div className="account-stat-block">
                      <div className="account-credits-label">Lyra Credits</div>
                      <div className="account-credits-value">
                        {credits.data?.is_unlimited ? '\u221E' : (credits.data?.credits.toLocaleString() ?? '—')}
                      </div>
                      <div className="account-credits-note">
                        {credits.data?.is_unlimited
                          ? `Unlimited access${user?.is_founder ? ' \u2014 thank you, Founder!' : ''}`
                          : '1 credit = 100 tokens'}
                      </div>
                      {user?.next_grant_date && (
                        <div className="account-credits-note" style={{ marginTop: '4px', fontSize: '0.8em', opacity: 0.7 }}>
                          Next grant: {new Date(user.next_grant_date).toLocaleDateString()}
                        </div>
                      )}
                      {credits.data && !credits.data.is_unlimited && user?.tier === 'free' && (
                        <a
                          href={MEE6_URL}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="account-upgrade-link"
                          style={{
                            display: 'inline-block',
                            marginTop: '8px',
                            padding: '6px 14px',
                            background: '#c02023',
                            color: '#fff',
                            borderRadius: 0,
                            fontSize: '0.85em',
                            textDecoration: 'none',
                          }}
                        >
                          Subscribe
                        </a>
                      )}
                    </div>
                    {playerStats && (
                      <div className="account-stat-block">
                        <div className="account-credits-label">Card Game</div>
                        <div className="account-card-stats-grid">
                          <div className="account-mini-stat">
                            <span className="account-mini-stat-value">{playerStats.xp}</span>
                            <span className="account-mini-stat-label">XP</span>
                          </div>
                          <div className="account-mini-stat">
                            <span className="account-mini-stat-value">{playerStats.total_cards}</span>
                            <span className="account-mini-stat-label">Cards</span>
                          </div>
                          <div className="account-mini-stat">
                            <span className="account-mini-stat-value">{playerStats.wins}/{playerStats.losses}</span>
                            <span className="account-mini-stat-label">W/L</span>
                          </div>
                          <div className="account-mini-stat">
                            <span className="account-mini-stat-value">{playerStats.daily_streak}d</span>
                            <span className="account-mini-stat-label">Streak</span>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>

                  {credits.status === 'failed' && <div role="alert">Could not load credits and history.</div>}
                  {stats.status === 'failed' && <div role="alert">Could not load card game stats.</div>}

                  {/* Daily reward + Starter buttons */}
                  <div className="account-card-actions">
                    <button
                      className="account-action-btn daily"
                      onClick={claimDaily}
                      disabled={claimingDaily}
                    >
                      {claimingDaily ? 'Claiming...' : 'Daily Reward'}
                    </button>
                    {playerStats && !playerStats.has_claimed_starter && (
                      <button
                        className="account-action-btn starter"
                        onClick={claimStarter}
                        disabled={claimingStarter}
                      >
                        {claimingStarter ? 'Claiming...' : 'Claim Starter Deck'}
                      </button>
                    )}
                  </div>
                  {actionResult && <div className="account-daily-result">{actionResult}</div>}

                  <button className="account-logout-btn" onClick={logout}>
                    Sign Out
                  </button>
                </div>

                {/* Credit grants */}
                {grants && grants.length > 0 && (() => {
                  const sorted = [...grants].sort((a, b) =>
                    new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
                  )
                  const visible = grantsExpanded ? sorted : sorted.slice(0, 10)
                  return (
                    <div className="account-section">
                      <h3 className="account-section-title">Credit Grants</h3>
                      <div className="account-table-wrap">
                        <table className="account-table">
                          <thead>
                            <tr>
                              <th>Date</th>
                              <th>Reason</th>
                              <th>Period</th>
                              <th>Credits</th>
                            </tr>
                          </thead>
                          <tbody>
                            {visible.map((g, i) => (
                              <tr key={i}>
                                <td>{new Date(g.created_at).toLocaleDateString()}</td>
                                <td>{REASON_LABELS[g.reason] || g.reason}</td>
                                <td>{g.grant_period || '\u2014'}</td>
                                <td className={g.amount >= 0 ? 'account-credits-positive' : 'account-credits-negative'}>
                                  {g.amount > 0 ? '+' : ''}{g.amount.toLocaleString()}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {sorted.length > 10 && (
                        <button className="account-expand-btn" onClick={() => setGrantsExpanded(!grantsExpanded)}>
                          <span className={`account-expand-arrow ${grantsExpanded ? 'expanded' : ''}`}>{'\u25B6'}</span>
                          {grantsExpanded ? 'Show less' : `Show all ${sorted.length}`}
                        </button>
                      )}
                    </div>
                  )
                })()}

                {/* Usage history */}
                {usage && usage.length > 0 && (() => {
                  const sorted = [...usage].sort((a, b) =>
                    new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
                  )
                  const visible = usageExpanded ? sorted : sorted.slice(0, 10)
                  return (
                    <div className="account-section">
                      <h3 className="account-section-title">Recent Usage</h3>
                      <div className="account-table-wrap">
                        <table className="account-table">
                          <thead>
                            <tr>
                              <th>Date</th>
                              <th>Input</th>
                              <th>Output</th>
                              <th>Web</th>
                              <th>Credits</th>
                            </tr>
                          </thead>
                          <tbody>
                            {visible.map((u, i) => (
                              <tr key={i}>
                                <td>{new Date(u.created_at).toLocaleDateString()}</td>
                                <td>{u.input_tokens.toLocaleString()}</td>
                                <td>{u.output_tokens.toLocaleString()}</td>
                                <td>{u.web_search_requests > 0 ? u.web_search_requests : ''}</td>
                                <td className="account-credits-negative">-{u.credits_used}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {sorted.length > 10 && (
                        <button className="account-expand-btn" onClick={() => setUsageExpanded(!usageExpanded)}>
                          <span className={`account-expand-arrow ${usageExpanded ? 'expanded' : ''}`}>{'\u25B6'}</span>
                          {usageExpanded ? 'Show less' : `Show all ${sorted.length}`}
                        </button>
                      )}
                    </div>
                  )
                })()}
              </>
            )}

            {/* ============ LIKES AND BOOKMARKS ============ */}
            {(tab === 'likes' || tab === 'bookmarks') && (
              <div className="account-section">
                {sites.status === 'failed' ? (
                  <div role="alert">Could not load your {tab}.</div>
                ) : !sites.data ? (
                  <div className="account-loading">Loading {tab}...</div>
                ) : sites.data.length === 0 ? (
                  <div className="account-empty-tab">
                    {tab === 'likes' ? 'No liked sites yet. Explore the map and like sites you find interesting!'
                      : 'No bookmarked sites yet. Bookmark sites to save them for later!'}
                  </div>
                ) : (
                  <div className="account-site-grid">
                    {sites.data.map(s => {
                      const flagUrl = s.country ? getCountryFlatFlagUrl(s.country) : null
                      return (
                        <a key={s.id} href={`/site.html?id=${s.id}`} className="account-site-card">
                          {s.thumbnail_url ? (
                            <img src={s.thumbnail_url} alt="" className="account-site-thumb" />
                          ) : (
                            <div className="account-site-thumb-empty" />
                          )}
                          <div className="account-site-info">
                            <span className="account-site-name">{s.name}</span>
                            {s.country && (
                              <span className="account-site-country">
                                {flagUrl && <img src={flagUrl} alt="" className="account-site-flag" />}
                                {s.country}
                              </span>
                            )}
                          </div>
                        </a>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {/* ============ ACHIEVEMENTS TAB ============ */}
            {tab === 'achievements' && (
              <>
                {checkFailed && <div role="alert">Could not check for newly unlocked achievements.</div>}
                {claimError && <div role="alert">{claimError}</div>}
                {achievements.status === 'failed' ? (
                  <div role="alert">Could not load achievements.</div>
                ) : !achievements.data ? (
                  <div className="account-loading">Loading achievements...</div>
                ) : (
                  <AchievementsTab
                    achievements={achievements.data.achievements}
                    filter={achievementFilter}
                    setFilter={setAchievementFilter}
                    onClaim={claimAchievement}
                    claimingId={claimingAchievement}
                  />
                )}
              </>
            )}

            {/* ============ COLLECTION TAB (includes empire cards) ============ */}
            {tab === 'collection' && (
              <>
                <CollectionBrowser key={playerStats?.total_cards ?? 0} token={token} />
                <div className="account-section" style={{ marginTop: '2rem' }}>
                  <h3 className="account-section-title">Empire Cards</h3>
                  <EmpireCollectionTab token={token} />
                </div>
              </>
            )}

            {/* ============ DECKBUILDER TAB ============ */}
            {tab === 'deckbuilder' && (
              <DeckBuilder token={token} />
            )}

            {/* ============ ADMIN TAB ============ */}
            {tab === 'admin' && user?.is_founder && (
              <div className="account-section admin-panel">
                <h3 className="account-section-title">Admin — Credit Management</h3>

                <input
                  type="text"
                  className="admin-search"
                  placeholder="Search users by name..."
                  value={filters.query}
                  onChange={e => setFilters({ ...filters, query: e.target.value, delay: 300 })}
                  disabled={writing}
                />

                {/* Bulk grant section */}
                <div className="admin-bulk-section">
                  <button
                    className="account-expand-btn"
                    onClick={() => setBulkExpanded(!bulkExpanded)}
                    style={{ marginTop: 0, marginBottom: bulkExpanded ? 10 : 0 }}
                  >
                    <span className={`account-expand-arrow ${bulkExpanded ? 'expanded' : ''}`}>{'\u25B6'}</span>
                    Bulk Grant
                  </button>
                  {bulkExpanded && (
                    <div className="admin-bulk-controls">
                      <select
                        className="admin-bulk-select"
                        value={bulkRole}
                        disabled={applying}
                        onChange={e => { setBulkRole(e.target.value); setBulk({ status: 'idle' }) }}
                      >
                        <option value="">Select role...</option>
                        {Object.entries(ROLE_DISPLAY).map(([id, info]) => (
                          <option key={id} value={id}>{info.name}</option>
                        ))}
                      </select>
                      <input
                        type="number"
                        className="admin-amount-input"
                        value={bulkInput}
                        disabled={applying}
                        onChange={e => { setBulkInput(e.target.value); setBulk({ status: 'idle' }) }}
                        style={{ maxWidth: 100 }}
                      />
                      <button
                        className="admin-apply-btn"
                        onClick={fetchBulkPreview}
                        disabled={!canPreview || writing || bulk.status === 'loading'}
                        style={{ opacity: !canPreview ? 0.4 : 1 }}
                      >
                        Preview
                      </button>
                    </div>
                  )}
                  {bulk.status === 'failed' && bulkExpanded && (
                    <div className="admin-error" role="alert">Could not load the bulk grant preview.</div>
                  )}
                  {(bulk.status === 'ready' || bulk.status === 'applying') && bulkExpanded && (
                    <div className="admin-bulk-preview">
                      Add <strong>+{bulk.amount.toLocaleString()}</strong> credits to{' '}
                      <strong>{bulk.count}</strong>{' '}
                      {ROLE_DISPLAY[bulk.role].name} users?
                      <button
                        className="admin-apply-btn"
                        onClick={applyBulkGrant}
                        disabled={writing || bulk.count === 0}
                        style={{ marginLeft: 10 }}
                      >
                        {applying ? 'Applying...' : 'Apply'}
                      </button>
                    </div>
                  )}
                </div>

                {/* Role filter chips */}
                <div className="admin-role-filters">
                  {Object.entries(ROLE_DISPLAY).map(([id, info]) => {
                    const active = filters.roles.has(id)
                    return (
                      <button
                        key={id}
                        className={`admin-role-chip ${active ? 'active' : ''}`}
                        style={{
                          borderColor: active ? info.color : `${info.color}44`,
                          background: active ? `${info.color}25` : 'transparent',
                          color: active ? info.color : `${info.color}99`,
                        }}
                        disabled={writing}
                        onClick={() => toggleRoleFilter(id)}
                      >
                        {ROLE_SHORT[id] || info.name.slice(0, 2)}
                      </button>
                    )
                  })}
                </div>

                {notice && <div className={`admin-${notice.kind}`}>{notice.text}</div>}

                {admin.status === 'failed' ? (
                  <div className="admin-error" role="alert">Failed to load users</div>
                ) : !admin.data ? (
                  <div className="admin-loading">Loading users...</div>
                ) : (
                  <div className="admin-user-list">
                    {admin.data.users.map(u => (
                      <div
                        key={u.id}
                        className={`admin-user-row ${selectedUser?.id === u.id ? 'selected' : ''}`}
                        onClick={() => {
                          setSelectedId(selectedId === u.id ? null : u.id)
                          setNotice(null)
                        }}
                      >
                        {u.avatar_url ? (
                          <img src={u.avatar_url} alt={u.username} className="admin-user-avatar" />
                        ) : (
                          <div className="admin-user-avatar-placeholder">
                            {u.username.charAt(0).toUpperCase()}
                          </div>
                        )}
                        <span className="admin-user-name">{u.username}</span>
                        <div className="admin-user-badges">
                          {(u.roles || []).map(roleId => {
                            const info = ROLE_DISPLAY[roleId]
                            if (!info) return null
                            const short = ROLE_SHORT[roleId] || info.name.slice(0, 2)
                            return (
                              <span
                                key={roleId}
                                className="account-badge"
                                style={{ color: info.color, borderColor: `${info.color}44`, background: `${info.color}18` }}
                                title={info.name}
                              >
                                {short}
                              </span>
                            )
                          })}
                        </div>
                        <span className="admin-user-credits">
                          {u.is_unlimited ? '\u221E' : u.credits.toLocaleString()}
                        </span>
                      </div>
                    ))}
                    {admin.data.users.length === 0 && (
                      <div className="admin-loading">No users found</div>
                    )}
                  </div>
                )}

                {/* Credit adjustment form */}
                {selectedUser && (
                  <div className="admin-credit-form">
                    <div className="admin-credit-form-header">
                      Adjust credits for <strong>{selectedUser.username}</strong>
                      <span className="admin-credit-form-current">
                        (current: {selectedUser.is_unlimited ? '\u221E' : selectedUser.credits.toLocaleString()})
                      </span>
                    </div>
                    <div className="admin-credit-controls">
                      <ActionDropdown value={creditAction} onChange={setCreditAction} />
                      <input
                        type="number"
                        className="admin-amount-input"
                        value={creditInput}
                        onChange={e => setCreditInput(e.target.value)}
                      />
                      <button
                        className="admin-apply-btn"
                        disabled={writing || creditAmount === null}
                        onClick={() => handleCreditAdjust(creditAction, creditAmount)}
                      >
                        Apply
                      </button>
                    </div>
                    <div className="admin-shortcuts">
                      <button className="admin-shortcut-btn add" disabled={writing} onClick={() => handleCreditAdjust('add', 100)}>
                        +100
                      </button>
                      <button className="admin-shortcut-btn add" disabled={writing} onClick={() => handleCreditAdjust('add', 500)}>
                        +500
                      </button>
                      <button className="admin-shortcut-btn add" disabled={writing} onClick={() => handleCreditAdjust('add', 1000)}>
                        +1000
                      </button>
                      {!selectedUser.is_unlimited && (
                        <button className="admin-shortcut-btn set" disabled={writing} onClick={() => handleCreditAdjust('set_unlimited', 1)}>
                          Set Unlimited
                        </button>
                      )}
                      {selectedUser.is_unlimited && (
                        <button className="admin-shortcut-btn remove" disabled={writing} onClick={() => handleCreditAdjust('set_unlimited', 0)}>
                          Remove Unlimited
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
