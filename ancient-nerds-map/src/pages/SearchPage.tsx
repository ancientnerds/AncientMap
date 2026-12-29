import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import PageHeader from '../components/layout/PageHeader'
import LocalBookmarks from '../components/LocalBookmarks'
import { NervLoadingBar } from '../components/NervLoadingBar'
import { SiteCard, ViewOnGlobeLink } from '../components/SiteCard'
import { SearchFilters } from '../components/SearchFilters'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import FeedbackPrompt from '../components/FeedbackPrompt'
import { MIN_API_QUERY, MIN_LOCAL_PREVIEW, useSiteSearch, type SourceInfo } from '../hooks/useSiteSearch'
import { DEFAULT_AGE_RANGE, extractCountry, isSelectionFiltered } from '../utils/searchUtils'
import { SiteData, fetchSites, getCurrentSites, addSourceSites, getSourceColor, getDefaultEnabledSourceIds } from '../data/sites'
import { parseApiSites } from '../data/apiSites'
import { DataStore, DEFAULT_SOURCE_PRIORITY } from '../data/DataStore'
import { SourceLoader, type SourceLoads } from '../services/SourceLoader'
import { config } from '../config'
import { apiDetailToSiteData } from '../utils/siteApi'
import type { SourceMeta } from '../types/data'
import '../styles/search-page.css'

const RANDOM_PAGE_SIZE = 50
type Failure = { error: string }
type RandomDraw = 'idle' | 'loading' | Failure | { pool: SiteData[]; visible: number }

function reason(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

// A new source adds choices by default. Keep the visitor's exclusions.
function useSelection(choices: string[]) {
  const [excluded, setExcluded] = useState<Set<string>>(() => new Set())
  const selected = useMemo(() => choices.filter(choice => !excluded.has(choice)), [choices, excluded])
  const change = (next: string[]) => {
    const enabled = new Set(next)
    setExcluded(new Set(choices.filter(choice => !enabled.has(choice))))
  }
  return [selected, change] as const
}

export default function SearchPage() {
  const searchInputRef = useRef<HTMLInputElement>(null)
  const [sites, setSites] = useState<SiteData[]>([])
  const categories = useMemo(() => [...new Set(sites.map(s => s.category).filter(Boolean))].sort(), [sites])
  const countries = useMemo(() => [...new Set(sites.map(s => extractCountry(s.location)).filter(c => c !== 'Unknown'))].sort(), [sites])
  const [selectedCategories, setSelectedCategories] = useSelection(categories)
  const [selectedCountries, setSelectedCountries] = useSelection(countries)
  const [selectedSources, setSelectedSources] = useState<string[]>([])
  const [ageRange, setAgeRange] = useState<[number, number]>(DEFAULT_AGE_RANGE)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [selectedSite, setSelectedSite] = useState<SiteData | null>(null)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [startup, setStartup] = useState<'loading' | 'ready' | Failure>('loading')
  const isLoading = startup !== 'ready'
  const [loadingProgress, setLoadingProgress] = useState(5)

  const [sourcesMeta, setSourcesMeta] = useState<Record<string, SourceMeta>>({})
  const [sourceLoads, setSourceLoads] = useState<SourceLoads>({})
  const [searchAllSources, setSearchAllSources] = useState(false)
  const [draw, setDraw] = useState<RandomDraw>('idle')
  const randomSites = typeof draw === 'object' && 'pool' in draw ? draw.pool.slice(0, draw.visible) : []
  // Typing, clearing or picking another card/draw supersedes the pending request.
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])

  // Crawl progress while fetching (5 → 70).
  useEffect(() => {
    if (startup !== 'loading') return
    const interval = setInterval(() => {
      setLoadingProgress(p => Math.min(p + 1, 70))
    }, 120)
    return () => clearInterval(interval)
  }, [startup])

  // The field is disabled while the sites load, so autoFocus on the input lands
  // on a disabled element and does nothing - the page opened with the caret
  // nowhere. Focus it once the load is over and the field can take focus.
  useEffect(() => {
    if (!isLoading) searchInputRef.current?.focus()
  }, [isLoading])

  // Load default source on mount
  useEffect(() => {
    let active = true
    async function loadData() {
      const data = await fetchSites()
      if (!active) return
      setLoadingProgress(85)
      setSites(data)

      const sources = DataStore.getSources()
      const metaMap: Record<string, SourceMeta> = {}
      for (const source of sources) metaMap[source.id] = source
      setSourcesMeta(metaMap)

      const defaultIds = getDefaultEnabledSourceIds()
      setSelectedSources(defaultIds)
      setSourceLoads(Object.fromEntries(defaultIds.map(id => [id, 'loaded' as const])))
      setLoadingProgress(100)
      setStartup('ready')
    }
    loadData().catch(error => {
      if (active) setStartup({ error: reason(error) })
    })
    return () => { active = false }
  }, [])

  const sources: SourceInfo[] = useMemo(() => {
    const result: SourceInfo[] = []
    for (const [sourceId, meta] of Object.entries(sourcesMeta)) {
      result.push({
        id: sourceId,
        name: meta?.name || sourceId.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()),
        color: meta?.color || getSourceColor(sourceId),
        count: meta.recordCount || 0,
        primary: meta?.isPrimary,
        priority: meta?.priority ?? DEFAULT_SOURCE_PRIORITY,
      })
    }
    return result.sort((a, b) => {
      if (a.priority !== b.priority) return a.priority - b.priority
      return b.count - a.count
    })
  }, [sourcesMeta])

  const sourceNameMap = useMemo(() => {
    const map: Record<string, string> = {}
    for (const s of sources) map[s.id] = s.name
    return map
  }, [sources])

  const handleSourceChange = useCallback((newSources: string[]) => {
    setSelectedSources(newSources)
    const toLoad = newSources.filter(id => sourceLoads[id] !== 'loaded' && sourceLoads[id] !== 'loading')
    if (toLoad.length === 0) return
    setSourceLoads(prev => ({ ...prev, ...Object.fromEntries(toLoad.map(id => [id, 'loading' as const])) }))
    SourceLoader.loadSources(toLoad, {
      onSourceLoaded: (sourceId, loadedSites) => {
        addSourceSites(sourceId, loadedSites)
        setSourceLoads(prev => ({ ...prev, [sourceId]: 'loaded' }))
        setSites(getCurrentSites())
      },
      onSourceError: (sourceId, error) => {
        setSourceLoads(prev => ({ ...prev, [sourceId]: { error } }))
      },
    })
  }, [sourceLoads])

  const search = useSiteSearch({
    sites, sourceNameMap, selectedSources, selectedCategories,
    allCategories: categories, selectedCountries,
    allCountries: countries, ageRange, searchAllSources, applyFiltersToSearch: true,
    detailsReady: true, // fetchSites() loads the full payload
    quickLocalSearch: true,
    // A query the loaded sources cannot answer at all is answered from the whole
    // database instead of showing nothing, and the chip below says so.
    widenToAllSources: true,
  })

  // The whole database is searched because the visitor chose it, or because
  // their own sources held no match for what they typed.
  const allSourcesActive = search.allSourcesActive
  const queryLength = search.searchQuery.trim().length
  const showResults = queryLength >= MIN_LOCAL_PREVIEW
  const localPreview = showResults && queryLength < MIN_API_QUERY
  const sitesById = useMemo(() => new Map(sites.map(site => [site.id, site])), [sites])

  // One click on the chip turns the search off - and stops the automatic
  // widening too, so a query the visitor has already answered for themselves
  // is not widened again behind their back.
  const toggleAllSources = useCallback(() => {
    const next = !allSourcesActive
    setSearchAllSources(next)
    if (!next) search.dismissAutoAllSources()
  }, [allSourcesActive, search.dismissAutoAllSources])

  const resetResults = useCallback(() => {
    request.current?.abort()
    setDetailError(null)
    setDraw('idle')
  }, [])

  // A downloaded site can still be opened offline. A withdrawal (410) must
  // never reopen an outdated record from the bulk payload.
  const handleCardClick = useCallback(async (result: { id: string }) => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setDetailError(null)
    const site = sitesById.get(result.id)
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/${result.id}`, { signal: controller.signal })
      if (controller.signal.aborted) return
      if (!res.ok) {
        setDetailError(`Could not load site details (HTTP ${res.status}).`)
        if (site && res.status !== 404 && res.status !== 410) setSelectedSite(site)
        return
      }
      const detail = apiDetailToSiteData(await res.json())
      if (!controller.signal.aborted) setSelectedSite(site ? { ...site, ...detail, title: site.title || detail.title } : detail)
    } catch (error) {
      if (controller.signal.aborted) return
      setDetailError(`Could not load site details (${reason(error)}).`)
      if (site) setSelectedSite(site)
    }
  }, [sitesById])

  // Keep the current cards mounted while the next keystroke is debouncing.
  const resultCards = useMemo(() => search.searchResults.map(result => {
    const site = sitesById.get(result.id) || result
    return (
      <SiteCard
        key={result.id}
        flowTeaser
        site={site}
        sourceName={result.sourceName}
        sourceColor={result.sourceColor}
        onClick={() => handleCardClick(result)}
        actions={<ViewOnGlobeLink siteId={result.id} />}
      />
    )
  }), [search.searchResults, sitesById, handleCardClick])

  const doShuffle = useCallback((allSites: SiteData[]) => {
    const pool = allSites.filter(s => selectedSources.includes(s.sourceId))
    const shuffled = [...pool].sort(() => Math.random() - 0.5)
    setDraw({ pool: shuffled, visible: RANDOM_PAGE_SIZE })
  }, [selectedSources])

  const fetchApiRandom = useCallback(async () => {
    const controller = new AbortController()
    request.current = controller
    setDraw('loading')
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/random?limit=200`, { signal: controller.signal })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const pool = parseApiSites(await res.json())
      if (!controller.signal.aborted) setDraw({ pool, visible: RANDOM_PAGE_SIZE })
    } catch (error) {
      if (!controller.signal.aborted) setDraw({ error: reason(error) })
    }
  }, [])

  const handleRandom = useCallback(() => {
    if (isLoading) return
    search.setSearchQuery('')
    resetResults()

    if (allSourcesActive) {
      fetchApiRandom()
      return
    }

    doShuffle(sites)
  }, [sites, search, allSourcesActive, isLoading, doShuffle, fetchApiRandom, resetResults])

  // /search.html?random — the homepage portal (LandingLive.tsx) opens the page
  // on a random draw, because an empty search bar is a view of nothing. The
  // same draw as the Random button, once the sites are in; once only.
  const wantsRandom = useRef(new URLSearchParams(window.location.search).has('random'))
  useEffect(() => {
    if (isLoading || !wantsRandom.current) return
    wantsRandom.current = false
    doShuffle(sites)
  }, [isLoading, sites, doShuffle])

  const hasActiveFilters = selectedSources.length !== sources.length ||
    isSelectionFiltered(selectedCategories, categories) ||
    isSelectionFiltered(selectedCountries, countries) ||
    ageRange[0] !== DEFAULT_AGE_RANGE[0] || ageRange[1] !== DEFAULT_AGE_RANGE[1]

  return (
    <div className="search-page">
      <div className="search-top-sticky">
        <PageHeader currentPage="search" speechBubble="Search 1.7M+ archaeological sites instantly — click any card to see details or view it on the globe">
          <span className="page-header-title">Search</span>
        </PageHeader>
        <div className="search-bar-wrap">
          <div className="search-bar-inner">
            <svg className="search-bar-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input
              ref={searchInputRef}
              type="text"
              className="search-bar-input"
              aria-label="Search archaeological sites"
              placeholder={typeof startup === 'object' ? 'Search unavailable' : isLoading ? 'Loading sites...' : 'Search archaeological sites...'}
              value={search.searchQuery}
              onChange={e => { search.setSearchQuery(e.target.value); resetResults() }}
              disabled={isLoading}
            />
            {(search.searchQuery || draw !== 'idle') && (
              <button
                className="search-bar-clear"
                onClick={() => { search.setSearchQuery(''); resetResults(); searchInputRef.current?.focus() }}
                title="Clear search"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" />
                </svg>
              </button>
            )}
            <button
              className={`news-page-chip${allSourcesActive ? ' active' : ''}`}
              onClick={toggleAllSources}
              aria-pressed={allSourcesActive}
              title={search.autoAllSources
                ? 'All sources - switched on because your sources had no match. Click to search only your sources.'
                : 'Search every source, not just the ones you picked'}
            >
              All sources
            </button>
            <button
              className="search-bar-random-btn"
              onClick={handleRandom}
              disabled={isLoading}
              title="Show random sites"
            >
              Random
            </button>
            <button
              className={`search-bar-filter-btn${filtersOpen ? ' active' : ''}${hasActiveFilters ? ' has-filters' : ''}`}
              onClick={() => setFiltersOpen(!filtersOpen)}
              aria-expanded={filtersOpen}
              aria-label="Filters"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
              </svg>
              <span className="search-filter-label">Filters</span>
            </button>
          </div>
        </div>
      </div>

      <div className="search-page-content">
        {!search.searchQuery.trim() && draw === 'idle' && <LocalBookmarks />}
        {filtersOpen && (
          <div className="search-filters-panel">
            <SearchFilters
              sources={sources} selectedSources={selectedSources} onSourceChange={handleSourceChange}
              categories={categories} selectedCategories={selectedCategories} onCategoryChange={setSelectedCategories}
              countries={countries} selectedCountries={selectedCountries} onCountryChange={setSelectedCountries}
              ageRange={ageRange} onAgeRangeChange={setAgeRange}
              loadedSourceIds={new Set(Object.keys(sourceLoads).filter(id => sourceLoads[id] === 'loaded'))}
              loadingSources={new Set(Object.keys(sourceLoads).filter(id => sourceLoads[id] === 'loading'))}
            />
          </div>
        )}

        {typeof startup === 'object' && (
          <div className="search-results-count" role="alert">Search unavailable ({startup.error}). Reload the page.</div>
        )}
        {selectedSources.map(id => {
          const load = sourceLoads[id]
          return typeof load === 'object' && (
            <div className="search-results-count" role="alert" key={id}>Could not load {sourceNameMap[id] || id} ({load.error}).</div>
          )
        })}
        {detailError && <div className="search-results-count" role="alert">{detailError}</div>}
        {typeof draw === 'object' && 'error' in draw && (
          <div className="search-results-count" role="alert">Could not load random sites ({draw.error}). Try again.</div>
        )}

        {showResults && (
          <div className="search-results-count" role="status" aria-atomic="true">
            {search.searchError ? <span>{search.searchError}</span> : search.isSearching ? <span>Searching...</span> : <span>{search.searchResults.length} site{search.searchResults.length !== 1 ? 's' : ''} found</span>}
            {localPreview && <span className="search-auto-note">Local results · {MIN_API_QUERY}+ characters for all sources</span>}
            {search.autoAllSources && <span className="search-auto-note">Not in your sources - all sources searched</span>}
          </div>
        )}

        {!showResults && !isLoading && draw === 'idle' && (
          <div className="search-prompt">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" strokeLinecap="round" strokeLinejoin="round" opacity="0.3">
              <circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <p>Type at least {MIN_LOCAL_PREVIEW} characters to search, or hit Random</p>
          </div>
        )}

        {startup === 'loading' && (
          <div className="search-loading-wrap">
            <NervLoadingBar label="LOADING" sublabel="FETCHING ARCHAEOLOGICAL SITES" progress={loadingProgress} />
          </div>
        )}

        {draw === 'loading' && (
          <div className="search-loading-wrap">
            <NervLoadingBar label="RANDOM" sublabel="FETCHING SITES" />
          </div>
        )}

        {showResults && resultCards.length > 0 && (
          <div className="search-card-grid">{resultCards}</div>
        )}

        {!showResults && typeof draw === 'object' && 'pool' in draw && (
          <>
            <div className="search-results-count">
              <span>{randomSites.length} random sites</span>
            </div>
            <div className="search-card-grid">
              {randomSites.map(site => (
                <SiteCard
                  key={site.id}
                  flowTeaser
                  site={site}
                  sourceName={sourceNameMap[site.sourceId]}
                  sourceColor={getSourceColor(site.sourceId)}
                  onClick={() => handleCardClick(site)}
                  actions={<ViewOnGlobeLink siteId={site.id} />}
                />
              ))}
            </div>
            {draw.visible < draw.pool.length && (
              <div className="search-load-more">
                <button className="news-page-chip" onClick={() => setDraw({ ...draw, visible: draw.visible + RANDOM_PAGE_SIZE })}>
                  Load {RANDOM_PAGE_SIZE} more
                </button>
              </div>
            )}
          </>
        )}

        {queryLength >= MIN_API_QUERY && !search.isSearching && !search.searchError && search.searchResults.length === 0 && (
          <div className="search-prompt">
            <p>No sites found matching "{search.searchQuery}"{!allSourcesActive && ' — try enabling "All sources"'}</p>
            <FeedbackPrompt
              prompt="search_empty"
              question="What were you looking for?"
              placeholder="A site or a place"
            />
          </div>
        )}
      </div>

      {selectedSite && <SitePopupOverlay site={selectedSite} onClose={() => setSelectedSite(null)} />}
    </div>
  )
}
