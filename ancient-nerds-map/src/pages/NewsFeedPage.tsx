/**
 * NewsFeedPage - Dedicated full-page news feed with grid layout.
 * Accessed via /news.html (separate Vite entry point).
 */

import { useState, useEffect, useCallback, useRef, useMemo, lazy, Suspense } from 'react'
import { track } from '../analytics'
import { useNewsFeed } from '../components/news/useNewsFeed'
import { useNewsData } from '../components/news/useNewsData'
import { getCategoryColor, getPeriodColor } from '../data/sites'
import type { SiteData } from '../data/sites'
import type { NewsItemData, NewsStats, NewsFilters, ActiveFilters, TopicParam } from '../types/news'
import { getCountryFlatFlagUrl } from '../utils/countryFlags'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import PageHeader from '../components/layout/PageHeader'
import NewsTicker from '../components/layout/NewsTicker'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import NewsCard, { newsItemToCardProps } from '../components/news/NewsCard'
import SignificanceInfo from '../components/news/SignificanceInfo'
import {
  getNewsCategoryLabel,
  getTopicColor,
  sortTopics,
  getSignificanceNervStyle,
  significanceMode,
  significanceParams,
  significanceRange,
  neutralThreshold,
  nextSignificanceSort,
  type NewsSort,
} from '../components/news/significance'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import '../components/news/news-cards.css'

const LyraProfileModal = lazy(() => import('../components/LyraProfileModal'))

const COLLAPSED_MAX = 10

const NO_FILTERS: ActiveFilters = {
  channel: null, site: null, category: null, period: null, country: null, topic: null,
}

function ExpandableFilterRow({ label, count, searchable, children }: {
  label: string
  count: number
  searchable?: boolean
  children: React.ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const [filterText, setFilterText] = useState('')
  const items = Array.isArray(children) ? children : [children]

  // Filter items by search text if searchable
  const filtered = searchable && filterText
    ? items.filter(child => {
        const option = child as React.ReactElement
        const text = option.props['aria-label'] ?? option.key?.toString() ?? ''
        return text.toLowerCase().includes(filterText.toLowerCase())
      })
    : items

  const visible = expanded || filterText ? filtered : filtered.slice(0, COLLAPSED_MAX)
  const hasMore = filtered.length > COLLAPSED_MAX

  return (
    <div className="news-page-filter-row">
      <span className="news-page-filter-label">{label}</span>
      <div className="news-page-chips">
        {searchable && count > COLLAPSED_MAX && (
          <input
            type="text"
            className="news-filter-search"
            placeholder={`Filter...`}
            value={filterText}
            onChange={e => setFilterText(e.target.value)}
          />
        )}
        {visible}
        {hasMore && !filterText && (
          <button className="news-filter-expand" onClick={() => setExpanded(!expanded)}>
            {expanded ? '− less' : `+ ${count - COLLAPSED_MAX} more`}
          </button>
        )}
      </div>
    </div>
  )
}

function validFilters(data: NewsFilters): boolean {
  return [data.channels, data.categories, data.periods, data.countries, data.sites, data.news_categories]
    .every(Array.isArray) && (data.speculative_tags == null || Array.isArray(data.speculative_tags))
}

export default function NewsFeedPage() {
  const [showLyraProfile, setShowLyraProfile] = useState(false)
  const sentinelRef = useRef<HTMLDivElement>(null)
  const gridRef = useRef<HTMLDivElement>(null)
  const pageRef = useRef<HTMLDivElement>(null)
  const [columnCount, setColumnCount] = useState(3)

  // Pull-to-refresh — single enum prevents conflicting states
  const [pullY, setPullY] = useState(0)
  const [pullPhase, setPullPhase] = useState<'idle' | 'refreshing' | 'done'>('idle')
  const refreshingRef = useRef(false)
  const refreshRun = useRef(0)
  const doneTimer = useRef(0)

  // Site popup
  const [selectedSite, setSelectedSite] = useState<SiteData | null>(null)

  useEffect(() => {
    const el = gridRef.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      const w = entry.contentRect.width
      const cols = Math.max(1, Math.floor(w / 300))
      setColumnCount(cols)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Stats bar state
  const { data: stats, reload: reloadStats } = useNewsData<NewsStats>('/news/stats')

  // Multi-dimension filter state
  const filterOptions = useNewsData<NewsFilters>('/news/filters', validFilters)
  const filters = filterOptions.data
  const [activeFilters, setActiveFilters] = useState<ActiveFilters>(NO_FILTERS)
  const [filtersExpanded, setFiltersExpanded] = useState(false)

  // Significance + sort: always visible, coupled. The slider is a floor while
  // sorting by date or significance-descending and a ceiling when ascending
  // (see significanceParams). Dragging fires onChange per notch, so the fetch
  // hangs off the debounced copy while the slider itself follows the raw value.
  const [sort, setSort] = useState<NewsSort>('recent')
  const [threshold, setThreshold] = useState(0)
  // Debounced as ONE pair, not two values: a direction flip moves both at
  // once, and a lagging threshold would briefly pair "ceiling" with the old
  // floor value — "at most 0", which the API rejects (Query(ge=1)) before the
  // debounce catches up.
  const sigState = useMemo(() => ({ sort, threshold }), [sort, threshold])
  const activeSig = useDebouncedValue(sigState, 250)
  const sliderMode = significanceMode(sort)
  const sliderRange = significanceRange(sliderMode)
  // Gradient stop = thumb position, so it has to follow the mode's own range
  // (the ceiling starts at 1, not 0) instead of a flat threshold × 10.
  const sliderPercent =
    ((threshold - sliderRange.lo) / (sliderRange.hi - sliderRange.lo)) * 100

  const filterParams = useMemo(() => {
    const params = new URLSearchParams()
    if (activeFilters.channel) params.set('channel_id', activeFilters.channel)
    if (activeFilters.site) params.set('site_id', activeFilters.site)
    if (activeFilters.category) params.set('category', activeFilters.category)
    if (activeFilters.period) params.set('period', activeFilters.period)
    if (activeFilters.country) params.set('country', activeFilters.country)
    if (activeFilters.topic) params.set(activeFilters.topic.param, activeFilters.topic.value)
    const sigParams = significanceParams(activeSig.sort, activeSig.threshold)
    if (sigParams.min != null) params.set('min_significance', String(sigParams.min))
    if (sigParams.max != null) params.set('max_significance', String(sigParams.max))
    if (activeSig.sort !== 'recent') params.set('sort', activeSig.sort)
    return params.toString()
  }, [activeFilters, activeSig])
  const { items, page, hasMore, totalCount, loading, error, fetchPage, retry, headlinesOnly, toggleHeadlines, sourceError } = useNewsFeed(50, filterParams)

  const PULL_THRESHOLD = 70

  const endRefresh = useCallback(() => {
    refreshRun.current++
    window.clearTimeout(doneTimer.current)
    setPullPhase('idle')
    refreshingRef.current = false
  }, [])

  const doRefresh = useCallback(async () => {
    const run = ++refreshRun.current
    setPullPhase('refreshing')
    refreshingRef.current = true
    const t0 = Date.now()
    const loaded = await fetchPage(1)
    if (refreshRun.current !== run) return
    if (!loaded) return endRefresh()
    reloadStats()
    const elapsed = Date.now() - t0
    if (elapsed < 600) await new Promise(r => setTimeout(r, 600 - elapsed))
    if (refreshRun.current !== run) return
    setPullPhase('done')
    doneTimer.current = window.setTimeout(endRefresh, 900)   // unlock AFTER done phase ends
  }, [fetchPage, reloadStats, endRefresh])

  // A refresh speaks for the stories it loaded. Other filters (a new fetchPage)
  // or leaving the page end its indicator.
  useEffect(() => endRefresh, [fetchPage, endRefresh])

  const doRefreshRef = useRef(doRefresh)
  doRefreshRef.current = doRefresh

  // Infinite scroll — fetch next page from server when sentinel enters viewport.
  // Gated on error so a failed fetch doesn't auto-retry in a loop — the user
  // clears it via the Retry button, a filter change, or pull-to-refresh.
  useEffect(() => {
    if (!sentinelRef.current || !hasMore || page == null || loading || error) return
    let active = true
    const observer = new IntersectionObserver(
      entries => {
        if (active && entries[0].isIntersecting) {
          fetchPage(page + 1)
        }
      },
      { rootMargin: '200px' }
    )
    observer.observe(sentinelRef.current)
    return () => { active = false; observer.disconnect() }
  }, [hasMore, loading, error, page, fetchPage])

  // Pull-to-refresh: touch (mobile) + wheel/trackpad (desktop)
  useEffect(() => {
    const el = pageRef.current
    if (!el) return

    // --- Touch (mobile) ---
    let startY = 0
    let pulling = false
    let currentPull = 0

    const onTouchStart = (e: TouchEvent) => {
      // Don't start pull-to-refresh when touching inside scrollable filter body
      if ((e.target as HTMLElement).closest('.news-page-filters-body')) return
      if (el.scrollTop <= 0 && !refreshingRef.current) {
        startY = e.touches[0].clientY
      }
    }

    const onTouchMove = (e: TouchEvent) => {
      if (!startY || refreshingRef.current) return
      if (el.scrollTop > 0) {
        startY = 0
        currentPull = 0
        setPullY(0)
        return
      }
      const dy = e.touches[0].clientY - startY
      if (dy > 10) {
        pulling = true
        e.preventDefault()
        currentPull = Math.min(dy * 0.4, 100)
        setPullY(currentPull)
      }
    }

    const onTouchEnd = () => {
      if (pulling && currentPull >= PULL_THRESHOLD) {
        doRefreshRef.current()
      }
      setPullY(0)
      startY = 0
      pulling = false
      currentPull = 0
    }

    // --- Wheel / trackpad (desktop) ---
    let wheelPull = 0
    let wheelTimer = 0

    const onWheel = (e: WheelEvent) => {
      if (refreshingRef.current) return
      if (el.scrollTop > 0 || e.deltaY >= 0) {
        if (wheelPull > 0) {
          wheelPull = 0
          setPullY(0)
          window.clearTimeout(wheelTimer)
        }
        return
      }
      // At top, scrolling up (deltaY < 0)
      e.preventDefault()
      wheelPull = Math.min(wheelPull + Math.abs(e.deltaY) * 0.15, 100)
      setPullY(wheelPull)

      // Trigger immediately when threshold reached
      if (wheelPull >= PULL_THRESHOLD) {
        window.clearTimeout(wheelTimer)
        wheelPull = 0
        setPullY(0)
        doRefreshRef.current()
        return
      }

      // Didn't reach threshold — reset after user stops scrolling
      window.clearTimeout(wheelTimer)
      wheelTimer = window.setTimeout(() => {
        wheelPull = 0
        setPullY(0)
      }, 400)
    }

    el.addEventListener('touchstart', onTouchStart, { passive: true })
    el.addEventListener('touchmove', onTouchMove, { passive: false })
    el.addEventListener('touchend', onTouchEnd)
    el.addEventListener('wheel', onWheel, { passive: false })

    return () => {
      el.removeEventListener('touchstart', onTouchStart)
      el.removeEventListener('touchmove', onTouchMove)
      el.removeEventListener('touchend', onTouchEnd)
      el.removeEventListener('wheel', onWheel)
      window.clearTimeout(wheelTimer)
    }
  }, [])


  const handleFilterToggle = (dimension: Exclude<keyof ActiveFilters, 'topic'>, value: string | null) => {
    track('filter_toggle', { filter: String(dimension), value: value ?? 'none', context: 'news' })
    setActiveFilters(prev => ({
      ...prev,
      [dimension]: prev[dimension] === value ? null : value,
    }))
  }

  const handleTopicToggle = (param: TopicParam, value: string) => {
    track('filter_toggle', { filter: param, value, context: 'news' })
    setActiveFilters(prev => ({ ...prev, topic: prev.topic?.value === value ? null : { param, value } }))
  }

  // Badge on the "Filters" toggle counts only what the toggle hides — the
  // chip dimensions. Slider and sort sit in the bar in plain sight; counting
  // them reads as "why does it say 1, I didn't pick anything?".
  const activeFilterCount = Object.values(activeFilters).filter(Boolean).length
  const sig = significanceParams(sort, threshold)
  const isFiltered = activeFilterCount > 0 || sig.min != null || sig.max != null || sort !== 'recent'

  const resetAll = () => {
    setActiveFilters(NO_FILTERS)
    setThreshold(0)
    setSort('recent')
  }

  /**
   * Sort changes carry the threshold over — a floor of 7 becomes a ceiling of
   * 7. Only a slider still parked on its neutral end moves to the new mode's
   * neutral end, so "no significance filter" survives a direction flip.
   */
  const changeSort = (next: NewsSort) => {
    const from = significanceMode(sort)
    const to = significanceMode(next)
    if (from !== to && threshold === neutralThreshold(from)) setThreshold(neutralThreshold(to))
    setSort(next)
  }

  const columns = useMemo(() => {
    const cols: NewsItemData[][] = Array.from({ length: columnCount }, () => [])
    items.forEach((item, i) => cols[i % columnCount].push(item))
    return cols
  }, [items, columnCount])

  return (
    <div className="news-page" ref={pageRef}>
      {/* Sticky header: brand + Lyra in one line */}
      <PageHeader
        speechBubble="I monitor YouTube archaeology channels and extract discoveries in real-time"
        onAvatarClick={() => setShowLyraProfile(true)}
        currentPage="news"
      >
        <span className="page-header-title">Stories</span>
      </PageHeader>

      {/* Ticker tape */}
      <NewsTicker stats={stats} totalDisplayed={items.length} />

      {/* Multi-dimension filter section */}
      {filters && (
        <div className="news-page-filters">
          <div className="news-page-filters-bar">
            <button
              className="news-page-filters-toggle"
              onClick={() => setFiltersExpanded(prev => !prev)}
            >
              <svg
                className={filtersExpanded ? 'rotated' : ''}
                width="10"
                height="10"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
              >
                <path d="M9 18l6-6-6-6" />
              </svg>
              Filters
              {activeFilterCount > 0 && (
                <span className="news-page-filters-count">{activeFilterCount}</span>
              )}
            </button>
            {isFiltered && (
              <button className="news-page-filters-reset" onClick={resetAll}>
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </svg>
                Reset
              </button>
            )}
            {!loading && totalCount != null && totalCount > 0 && (
              <span className="news-page-result-count">{totalCount} result{totalCount !== 1 ? 's' : ''}</span>
            )}
            <div className="news-page-filters-bar-actions">
              {/* Significance slider. The filled side of the track follows the
                  mode: floor → filled from the left (what's cut off below),
                  ceiling → filled from the right. Native range inputs can't
                  express that, so the track is a gradient whose stop comes in
                  as --p. */}
              <label className="news-page-sig">
                <span className="news-page-sig-caption">
                  {sliderMode === 'max' ? 'Max Sig' : 'Min Sig'}
                </span>
                <input
                  type="range"
                  min={sliderRange.lo}
                  max={sliderRange.hi}
                  step={1}
                  value={threshold}
                  onChange={e => setThreshold(Number(e.target.value))}
                  className={`news-page-sig-slider${sliderMode === 'max' ? ' is-max' : ''}`}
                  style={{ '--p': `${sliderPercent}%` } as React.CSSProperties}
                  aria-label={sliderMode === 'max' ? 'Maximum significance' : 'Minimum significance'}
                />
                <span className="news-page-sig-value">{threshold}</span>
              </label>
              <SignificanceInfo mode={sliderMode} />
              <span className="news-page-filters-bar-separator" />
              <button
                className={`news-page-chip${sort === 'recent' ? ' active' : ''}`}
                onClick={() => changeSort('recent')}
                title="Newest stories first"
              >
                Latest
              </button>
              {/* Direction toggle: inactive → click sorts descending (biggest
                  finds first, ▼); active → click flips to ascending (▲). The
                  arrow slot always occupies space (visibility, not mounting),
                  otherwise the button widens on activation and the whole row
                  jumps. */}
              <button
                className={`news-page-chip${sort !== 'recent' ? ' active' : ''}`}
                onClick={() => changeSort(nextSignificanceSort(sort))}
                aria-pressed={sort !== 'recent'}
                title={sort === 'significance_asc'
                  ? 'Lowest significance first — click for highest first'
                  : 'Highest significance first — click for lowest first'}
              >
                Significance
                <span className={`news-page-sort-arrow${sort === 'recent' ? ' is-hidden' : ''}`} aria-hidden="true">
                  {sort === 'significance_asc' ? '▲' : '▼'}
                </span>
              </button>
              <span className="news-page-filters-bar-separator" />
              <button
                className={`news-page-chip${headlinesOnly ? ' active' : ''}`}
                onClick={toggleHeadlines}
              >
                Headlines
              </button>
            </div>
          </div>

          {filtersExpanded && (
            <div className="news-page-filters-body">
              {/* Channel row */}
              {filters.channels.length > 0 && (
                <ExpandableFilterRow
                  label="Channel"
                  count={filters.channels.length}
                >
                  {filters.channels.map(ch => (
                    <button
                      key={ch.id}
                      className={`news-page-chip${activeFilters.channel === ch.id ? ' active' : ''}`}
                      onClick={() => handleFilterToggle('channel', ch.id)}
                    >
                      {ch.name}
                    </button>
                  ))}
                </ExpandableFilterRow>
              )}

              {/* Category row */}
              {filters.categories.length > 0 && (
                <div className="news-page-filter-row">
                  <span className="news-page-filter-label">Category</span>
                  <div className="news-page-chips">
                    {filters.categories.map(cat => {
                      const color = getCategoryColor(cat)
                      return (
                        <button
                          key={cat}
                          className={`news-page-chip${activeFilters.category === cat ? ' active' : ''}`}
                          style={activeFilters.category !== cat && color ? { borderColor: color, color } : undefined}
                          onClick={() => handleFilterToggle('category', cat)}
                        >
                          {cat}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Period row */}
              {filters.periods.length > 0 && (
                <div className="news-page-filter-row">
                  <span className="news-page-filter-label">Period</span>
                  <div className="news-page-chips">
                    {filters.periods.map(p => {
                      const color = getPeriodColor(p)
                      return (
                        <button
                          key={p}
                          className={`news-page-chip${activeFilters.period === p ? ' active' : ''}`}
                          style={activeFilters.period !== p && color ? { borderColor: color, color } : undefined}
                          onClick={() => handleFilterToggle('period', p)}
                        >
                          {p}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Country row */}
              {filters.countries.length > 0 && (
                <ExpandableFilterRow
                  label="Country"
                  count={filters.countries.length}
                  searchable
                >
                  {filters.countries.map(c => {
                    const flagUrl = getCountryFlatFlagUrl(c)
                    return (
                      <button
                        key={c}
                        className={`news-page-chip${activeFilters.country === c ? ' active' : ''}`}
                        onClick={() => handleFilterToggle('country', c)}
                      >
                        {flagUrl && <img className="news-page-chip-flag" src={flagUrl} alt="" />}
                        {c}
                      </button>
                    )
                  })}
                </ExpandableFilterRow>
              )}

              {/* Site row */}
              {filters.sites.length > 0 && (
                <ExpandableFilterRow
                  label="Site"
                  count={filters.sites.length}
                  searchable
                >
                  {filters.sites.map(s => (
                    <button
                      key={s.id}
                      aria-label={s.name}
                      className={`news-page-chip${activeFilters.site === s.id ? ' active' : ''}`}
                      onClick={() => handleFilterToggle('site', s.id)}
                    >
                      {s.name}
                    </button>
                  ))}
                </ExpandableFilterRow>
              )}

              {/* Topic row (news categories + speculative tags merged, sorted scientific → fringe) */}
              {(filters.news_categories.length > 0 || (filters.speculative_tags && filters.speculative_tags.length > 0)) && (
                <div className="news-page-filter-row">
                  <span className="news-page-filter-label">Topic</span>
                  <div className="news-page-chips">
                    {sortTopics([...filters.news_categories, ...(filters.speculative_tags || [])]).map(topic => {
                      const color = getTopicColor(topic)
                      const isSpecTag = filters.speculative_tags?.includes(topic)
                      const isActive = activeFilters.topic?.value === topic
                      return (
                        <button
                          key={topic}
                          className={`news-page-chip${isActive ? ' active' : ''}`}
                          style={!isActive ? { borderColor: color, color } : undefined}
                          onClick={() => handleTopicToggle(isSpecTag ? 'speculative_tag' : 'news_category', topic)}
                        >
                          {getNewsCategoryLabel(topic)}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}

            </div>
          )}
        </div>
      )}

      {/* AI disclosure */}
      <AiNoticeBanner />
      {sourceError && <div role="alert">Site source names unavailable.</div>}

      {/* Pull-to-refresh zone */}
      <div
        className="news-page-pull-zone"
        style={{ height: pullPhase !== 'idle' ? 52 : pullY > 0 ? Math.min(pullY * 0.7, 52) : 0 }}
      >
        {pullPhase === 'done' ? (
          <div key="done" className="news-page-pull-spinner done">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="20 6 9 17 4 12" />
            </svg>
            <span className="news-page-pull-text">Updated</span>
          </div>
        ) : pullPhase === 'refreshing' ? (
          <div key="refreshing" className="news-page-pull-spinner spinning">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
              <polyline points="23 4 23 10 17 10" />
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
            </svg>
            <span className="news-page-pull-text">Refreshing</span>
          </div>
        ) : (
          <div key="pull" className={`news-page-pull-spinner${pullY >= PULL_THRESHOLD ? ' ready' : ''}`}>
            <svg
              width="18" height="18" viewBox="0 0 24 24"
              fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"
              style={{ transform: `rotate(${Math.min(pullY / PULL_THRESHOLD, 1) * 540}deg)` }}
            >
              <polyline points="23 4 23 10 17 10" />
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
            </svg>
            <span className="news-page-pull-text">
              {pullY >= PULL_THRESHOLD ? 'Release' : 'Pull to refresh'}
            </span>
          </div>
        )}
      </div>

      {/* Error state */}
      {filterOptions.state === 'failed' && (
        <div className="news-page-error" role="alert">
          Filters unavailable. <button onClick={filterOptions.reload}>Retry</button>
        </div>
      )}
      {error && (
        <div className="news-page-error">
          {error}
          <button onClick={retry}>Retry</button>
        </div>
      )}

      {/* Empty state */}
      {!error && !loading && items.length === 0 && (
        <div className="news-page-empty">
          {isFiltered
            ? 'No items match the current filters.'
            : 'No news items yet. Check back soon.'}
        </div>
      )}

      {/* Grid */}
      <div className="news-page-grid" ref={gridRef}>
        {columns.map((colItems, colIdx) => (
          <div key={colIdx} className="news-page-column">
            {colItems.map(item => (
              <div key={item.id} data-story-id={item.id} className="news-page-card" style={item.significance != null ? getSignificanceNervStyle(item.significance) : undefined}>
                <div className="news-page-card-body">
                  <NewsCard
                    {...newsItemToCardProps(item)}
                    size="lg"
                    headlinesOnly={headlinesOnly}
                    onSiteLoaded={setSelectedSite}
                  />
                </div>
              </div>
            ))}
          </div>
        ))}
      </div>

      {/* Loading / infinite scroll sentinel */}
      {loading && pullPhase !== 'refreshing' && (
        <div className="news-page-loading">Loading...</div>
      )}
      <div ref={sentinelRef} style={{ height: 1 }} />

      {showLyraProfile && (
        <Suspense fallback={null}>
          <LyraProfileModal onClose={() => setShowLyraProfile(false)} />
        </Suspense>
      )}

      {selectedSite && (
        <SitePopupOverlay site={selectedSite} onClose={() => setSelectedSite(null)} />
      )}
    </div>
  )
}
