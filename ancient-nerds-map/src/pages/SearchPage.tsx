import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import PageHeader from '../components/layout/PageHeader'
import LocalBookmarks from '../components/LocalBookmarks'
import { NervLoadingBar } from '../components/NervLoadingBar'
import { SiteCard, ViewOnGlobeLink } from '../components/SiteCard'
import { SearchFilters } from '../components/SearchFilters'
import { SitePopupOverlay } from '../components/SitePopupOverlay'
import FeedbackPrompt from '../components/FeedbackPrompt'
import { MIN_API_QUERY, MIN_LOCAL_PREVIEW, useSiteSearch, type SourceInfo } from '../hooks/useSiteSearch'
import { extractCountry } from '../utils/searchUtils'
import { SiteData, fetchSites, getCurrentSites, addSourceSites, getSourceColor, getDefaultEnabledSourceIds, resolvePeriod } from '../data/sites'
import { DataStore } from '../data/DataStore'
import { SourceLoader } from '../services/SourceLoader'
import { config } from '../config'
import { apiDetailToSiteData } from '../utils/siteApi'
import type { SourceMeta } from '../types/data'
import '../styles/search-page.css'

export default function SearchPage() {
  const searchInputRef = useRef<HTMLInputElement>(null)
  const [sites, setSites] = useState<SiteData[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [selectedCategories, setSelectedCategories] = useState<string[]>([])
  const [countries, setCountries] = useState<string[]>([])
  const [selectedCountries, setSelectedCountries] = useState<string[]>([])
  const [selectedSources, setSelectedSources] = useState<string[]>([])
  const [ageRange, setAgeRange] = useState<[number, number]>([-5000, 1500])
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [selectedSite, setSelectedSite] = useState<SiteData | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [loadingProgress, setLoadingProgress] = useState(5)

  const [sourcesMeta, setSourcesMeta] = useState<Record<string, SourceMeta>>({})
  const [loadedSourceIds, setLoadedSourceIds] = useState<Set<string>>(new Set())
  const [loadingSources, setLoadingSources] = useState<Set<string>>(new Set())
  const [searchAllSources, setSearchAllSources] = useState(false)
  const [randomSites, setRandomSites] = useState<SiteData[]>([])
  const randomPoolRef = useRef<SiteData[]>([])
  const [randomVisible, setRandomVisible] = useState(0)
  const [randomLoading, setRandomLoading] = useState(false)

  // Crawl progress while fetching (5 → 70 while isLoading)
  useEffect(() => {
    if (!isLoading) return
    const interval = setInterval(() => {
      setLoadingProgress(p => Math.min(p + 1, 70))
    }, 120)
    return () => clearInterval(interval)
  }, [isLoading])

  // The field is disabled while the sites load, so autoFocus on the input lands
  // on a disabled element and does nothing - the page opened with the caret
  // nowhere. Focus it once the load is over and the field can take focus.
  useEffect(() => {
    if (!isLoading) searchInputRef.current?.focus()
  }, [isLoading])

  // Load default source on mount
  useEffect(() => {
    async function loadData() {
      const data = await fetchSites()
      setLoadingProgress(85)
      setSites(data)

      const sources = DataStore.getSources()
      const metaMap: Record<string, SourceMeta> = {}
      for (const source of sources) metaMap[source.id] = source
      setSourcesMeta(metaMap)

      const cats = [...new Set(data.map(s => s.category).filter(Boolean))].sort()
      setCategories(cats)
      setSelectedCategories(cats)

      const ctry = [...new Set(data.map(s => extractCountry(s.location)).filter(c => c !== 'Unknown'))].sort()
      setCountries(ctry)
      setSelectedCountries(ctry)

      const defaultIds = getDefaultEnabledSourceIds()
      setSelectedSources(defaultIds)
      setLoadedSourceIds(new Set(defaultIds))
      setLoadingProgress(100)
      setIsLoading(false)
    }
    loadData()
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
        priority: meta?.priority ?? 999,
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

  const handleLoadSources = useCallback((sourceIdsToLoad: string[]) => {
    const toLoad = sourceIdsToLoad.filter(id => !loadedSourceIds.has(id) && !loadingSources.has(id))
    if (toLoad.length === 0) return
    setLoadingSources(prev => { const next = new Set(prev); toLoad.forEach(id => next.add(id)); return next })
    SourceLoader.loadSources(toLoad, {
      onSourceLoaded: (sourceId, loadedSites) => {
        addSourceSites(sourceId, loadedSites)
        setLoadedSourceIds(prev => new Set([...prev, sourceId]))
        setLoadingSources(prev => { const next = new Set(prev); next.delete(sourceId); return next })
        const allSites = getCurrentSites()
        setSites(allSites)
        const newCats = [...new Set(allSites.map(s => s.category).filter(Boolean))].sort()
        setCategories(newCats)
        setSelectedCategories(prev => { const missing = newCats.filter(c => !prev.includes(c)); return missing.length > 0 ? [...prev, ...missing] : prev })
        const newCtry = [...new Set(allSites.map(s => extractCountry(s.location)).filter(c => c !== 'Unknown'))].sort()
        setCountries(newCtry)
        setSelectedCountries(prev => { const missing = newCtry.filter(c => !prev.includes(c)); return missing.length > 0 ? [...prev, ...missing] : prev })
      },
      onSourceError: (sourceId) => {
        setLoadingSources(prev => { const next = new Set(prev); next.delete(sourceId); return next })
      },
    })
  }, [loadedSourceIds, loadingSources])

  const handleSourceChange = useCallback((newSources: string[]) => {
    setSelectedSources(newSources)
    const unloaded = newSources.filter(id => !loadedSourceIds.has(id) && !loadingSources.has(id))
    if (unloaded.length > 0) handleLoadSources(unloaded)
  }, [loadedSourceIds, loadingSources, handleLoadSources])

  const categoriesFromActiveSources = useMemo(() => {
    const activeSites = sites.filter(s => selectedSources.includes(s.sourceId))
    return [...new Set(activeSites.map(s => s.category).filter(Boolean))].sort()
  }, [sites, selectedSources])

  const search = useSiteSearch({
    sites, sourceNameMap, selectedSources, selectedCategories,
    allCategories: categoriesFromActiveSources, selectedCountries,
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

  // Card click — show popup overlay
  const handleCardClick = useCallback(async (result: { id: string }) => {
    let site = sitesById.get(result.id)
    if (site) {
      try {
        const res = await fetch(`${config.api.baseUrl}/sites/${result.id}`)
        if (res.ok) {
          const detail = await res.json()
          const apiData = apiDetailToSiteData(detail)
          site = { ...site, ...apiData, title: site.title || apiData.title }
        }
      } catch { /* use existing */ }
      setSelectedSite(site)
      return
    }
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/${result.id}`)
      if (res.ok) {
        const detail = await res.json()
        setSelectedSite(apiDetailToSiteData(detail))
      }
    } catch { /* ignore */ }
  }, [sitesById])

  // Keep the current cards mounted while the next keystroke is debouncing.
  const resultCards = useMemo(() => search.searchResults.map(result => {
    const site: SiteData = sitesById.get(result.id) || {
      id: result.id, title: result.title, location: result.location || '',
      category: result.category || 'Unknown', period: result.period || 'Unknown',
      periodStart: result.periodStart, description: result.description || '',
      cardDescription: result.cardDescription,
      image: result.image, sourceId: result.sourceId || '', coordinates: result.coordinates || [0, 0],
    }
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
    randomPoolRef.current = shuffled
    setRandomSites(shuffled.slice(0, 50))
    setRandomVisible(50)
  }, [selectedSources])

  const fetchApiRandom = useCallback(async () => {
    setRandomLoading(true)
    try {
      const res = await fetch(`${config.api.baseUrl}/sites/random?limit=200`)
      if (!res.ok) return
      const data = await res.json()
      const parsed: SiteData[] = (data.sites || []).map((s: { id: string; n: string; la: number; lo: number; s: string; t?: string; p?: number; pn?: string; d?: string; cd?: string; c?: string; u?: string }) => ({
        id: s.id,
        title: s.n,
        coordinates: [s.lo, s.la] as [number, number],
        category: s.t || 'Unknown',
        period: resolvePeriod(s.pn, s.p),
        periodStart: s.p ?? null,
        location: s.c || '',
        description: s.d || '',
        cardDescription: s.cd,
        sourceId: s.s,
        sourceUrl: s.u,
      }))
      randomPoolRef.current = parsed
      setRandomSites(parsed.slice(0, 50))
      setRandomVisible(50)
    } catch { /* ignore */ }
    setRandomLoading(false)
  }, [])

  const handleRandom = useCallback(() => {
    if (isLoading) return
    search.setSearchQuery('')

    if (allSourcesActive) {
      fetchApiRandom()
      return
    }

    doShuffle(sites)
  }, [sites, search, allSourcesActive, isLoading, doShuffle, fetchApiRandom])

  // /search.html?random — the homepage portal (LandingLive.tsx) opens the page
  // on a random draw, because an empty search bar is a view of nothing. The
  // same draw as the Random button, once the sites are in; once only.
  const wantsRandom = useRef(new URLSearchParams(window.location.search).has('random'))
  useEffect(() => {
    if (isLoading || !wantsRandom.current) return
    wantsRandom.current = false
    doShuffle(sites)
  }, [isLoading, sites, doShuffle])

  const handleLoadMoreRandom = useCallback(() => {
    const next = randomVisible + 50
    setRandomSites(randomPoolRef.current.slice(0, next))
    setRandomVisible(next)
  }, [randomVisible])

  const hasActiveFilters = selectedSources.length !== sources.length ||
    selectedCategories.length !== categories.length ||
    selectedCountries.length !== countries.length ||
    ageRange[0] !== -5000 || ageRange[1] !== 1500

  return (
    <div className="search-page">
      <div className="search-top-sticky">
        <PageHeader currentPage="search" speechBubble="Search 1M+ archaeological sites instantly — click any card to see details or view it on the globe">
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
              placeholder={isLoading ? 'Loading sites...' : 'Search archaeological sites...'}
              value={search.searchQuery}
              onChange={e => { search.setSearchQuery(e.target.value); if (randomSites.length) { setRandomSites([]); randomPoolRef.current = []; setRandomVisible(0) } }}
              disabled={isLoading}
            />
            {(search.searchQuery || randomSites.length > 0) && (
              <button
                className="search-bar-clear"
                onClick={() => { search.setSearchQuery(''); setRandomSites([]); randomPoolRef.current = []; setRandomVisible(0); searchInputRef.current?.focus() }}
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
        {!search.searchQuery.trim() && randomSites.length === 0 && <LocalBookmarks />}
        {filtersOpen && (
          <div className="search-filters-panel">
            <SearchFilters
              sources={sources} selectedSources={selectedSources} onSourceChange={handleSourceChange}
              categories={categories} selectedCategories={selectedCategories} onCategoryChange={setSelectedCategories}
              countries={countries} selectedCountries={selectedCountries} onCountryChange={setSelectedCountries}
              ageRange={ageRange} onAgeRangeChange={setAgeRange}
              loadedSourceIds={loadedSourceIds} loadingSources={loadingSources}
            />
          </div>
        )}

        {showResults && (
          <div className="search-results-count" role="status" aria-atomic="true">
            {search.searchError ? <span>{search.searchError}</span> : search.isSearching ? <span>Searching...</span> : <span>{search.searchResults.length} site{search.searchResults.length !== 1 ? 's' : ''} found</span>}
            {localPreview && <span className="search-auto-note">Local results · {MIN_API_QUERY}+ characters for all sources</span>}
            {search.autoAllSources && <span className="search-auto-note">Not in your sources - all sources searched</span>}
          </div>
        )}

        {!showResults && !isLoading && randomSites.length === 0 && (
          <div className="search-prompt">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" strokeLinecap="round" strokeLinejoin="round" opacity="0.3">
              <circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <p>Type at least {MIN_LOCAL_PREVIEW} characters to search, or hit Random</p>
          </div>
        )}

        {isLoading && (
          <div className="search-loading-wrap">
            <NervLoadingBar label="LOADING" sublabel="FETCHING ARCHAEOLOGICAL SITES" progress={loadingProgress} />
          </div>
        )}

        {randomLoading && (
          <div className="search-loading-wrap">
            <NervLoadingBar label="RANDOM" sublabel="FETCHING SITES" />
          </div>
        )}

        {showResults && resultCards.length > 0 && (
          <div className="search-card-grid">{resultCards}</div>
        )}

        {!showResults && randomSites.length > 0 && (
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
            {randomVisible < randomPoolRef.current.length && (
              <div className="search-load-more">
                <button className="news-page-chip" onClick={handleLoadMoreRandom}>
                  Load 50 more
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
