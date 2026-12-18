/**
 * Shared search hook used by both the globe (App.tsx) and standalone search page.
 * Encapsulates search query state, debouncing, API search, and client-side filtering.
 */

import { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import { SiteData, getCategoryColor, getPeriodColor, getSourceColor, resolvePeriod } from '../data/sites'
import {
  normalizeForSearch,
  periodToYear,
  extractCountry,
  searchWords,
  startsAWord,
  trigramSimilarity,
  trigrams,
  TYPO_MIN_LENGTH,
  TYPO_SIMILARITY,
} from '../utils/searchUtils'
import { haversineDistance } from '../utils/geoMath'
import { EmpirePolygonData, isSiteInEmpirePolygons } from '../utils/geometry'
import { config } from '../config'
import { apiDetailToSiteData } from '../utils/siteApi'
import { pageType, searchTerm, track } from '../analytics'

export interface SearchResult {
  id: string
  title: string
  category?: string
  categoryColor?: string
  location?: string
  period?: string
  periodStart?: number | null
  periodColor?: string
  sourceName?: string
  sourceColor?: string
  sourceId?: string
  sourceUrl?: string
  description?: string
  cardDescription?: string
  image?: string
  coordinates?: [number, number]
}

export interface SourceInfo {
  id: string
  name: string
  color: string
  count: number
  primary?: boolean
  priority: number
}

interface SpatialFilter {
  center: [number, number]  // [lng, lat]
  radius: number            // km
}

interface EmpireFilter {
  visibleEmpireIds: Set<string>
  empireSliderYears: Record<string, number>
  empirePolygons: Map<string, EmpirePolygonData>
}

export interface UseSiteSearchOptions {
  sites: SiteData[]
  sourceNameMap: Record<string, string>
  selectedSources: string[]
  selectedCategories: string[]
  allCategories: string[]
  selectedCountries: string[]
  allCountries: string[]
  ageRange: [number, number]
  searchAllSources: boolean
  applyFiltersToSearch: boolean
  /** Standalone page: preview loaded records after two characters, ahead of the API. */
  quickLocalSearch?: boolean
  /**
   * Answer from the whole database a query the visitor's own sources cannot
   * answer at all, and say so on the "All sources" button. The search page
   * passes `true`; the globe leaves it off, because there the same flag also
   * decides which dots the map draws, and that is the visitor's choice.
   */
  widenToAllSources?: boolean
  /**
   * The sites carry their detail fields (description etc.). The globe starts without
   * them; until they arrive a query answers nothing and reports `isSearching` instead of
   * results matched on half the data. The search page loads them up front: `true`.
   */
  detailsReady: boolean
  /** The globe can defer the full records until a query survives the debounce. */
  requestDetails?: () => void
  // Globe-only (optional — search page omits)
  spatialFilter?: SpatialFilter | null
  empireFilter?: EmpireFilter | null
}

export interface UseSiteSearchReturn {
  searchQuery: string
  setSearchQuery: (q: string) => void
  debouncedQuery: string
  searchResults: SearchResult[]
  apiSearchResults: SiteData[]
  isSearching: boolean
  /** The "All sources" API search for the current query failed (no answer): what to show instead of a count. */
  searchError: string | null
  /** The search answers from every source: the visitor's own choice, or the automatic one below. */
  allSourcesActive: boolean
  /** The whole database was searched because the visitor's own sources held no match. */
  autoAllSources: boolean
  /** The visitor turned the automatic widening off for the current query. */
  dismissAutoAllSources: () => void
  handleSearchResultSelect: (siteId: string, openPopup: boolean, onSiteClick: (site: SiteData) => void) => Promise<void>
}

export const MIN_LOCAL_PREVIEW = 2
export const MIN_API_QUERY = 3

/** Prepared only when a local search reaches the site. DataStore assigns
 *  details onto existing objects, so keep the inputs alongside the results. */
interface SiteWords {
  rawTitle: string
  rawPlace: string
  rawDescription: string
  title: string
  titleSpaceless: string
  aliases?: { raw: string; name: string; spaceless: string }[]
  place: string
  description: string
  nameTrigrams?: Set<string>[]
}

const SITE_WORDS = new WeakMap<SiteData, SiteWords>()

function siteWords(site: SiteData): SiteWords {
  const known = SITE_WORDS.get(site)
  if (known && known.rawTitle === site.title && known.rawPlace === site.location &&
      known.rawDescription === site.description && known.aliases?.length === site.altNames?.length &&
      !known.aliases?.some((alias, i) => alias.raw !== site.altNames?.[i])) {
    return known
  }
  const title = normalizeForSearch(site.title)
  const words = {
    rawTitle: site.title,
    rawPlace: site.location,
    rawDescription: site.description,
    title,
    titleSpaceless: title.replace(/ /g, ''),
    aliases: site.altNames?.map(raw => {
      const name = normalizeForSearch(raw)
      return { raw, name, spaceless: name.replace(/ /g, '') }
    }),
    place: site.location ? normalizeForSearch(site.location) : '',
    description: site.description ? normalizeForSearch(site.description) : '',
  }
  SITE_WORDS.set(site, words)
  return words
}

function startsName(text: SiteWords, word: string): boolean {
  return startsAWord(text.title, word) || !!text.aliases?.some(alias => startsAWord(alias.name, word))
}

/** Dots use a plain substring match, even when the results list also offers word or typo matches. */
export function matchesGlobeSearch(site: SiteData, normalizedQuery: string): boolean {
  const text = siteWords(site)
  return text.title.includes(normalizedQuery) ||
    !!text.aliases?.some(alias => alias.name.includes(normalizedQuery)) ||
    text.place.includes(normalizedQuery) ||
    text.description.includes(normalizedQuery)
}

/** Build the expensive trigrams only for a typo fallback. They expire with the names. */
function nameTrigrams(text: SiteWords): Set<string>[] {
  if (!text.nameTrigrams) {
    const names = [text.title, ...(text.aliases?.map(alias => alias.name) ?? [])]
    text.nameTrigrams = names.flatMap(n => n.split(/[^\p{L}\p{N}]+/u)).filter(w => w.length >= 3).map(trigrams)
  }
  return text.nameTrigrams
}

/** A site the card can say something about: the visitor reads a teaser, not
 *  just a name on a map. Read on production 2026-10-04: 1,595,613 of the
 *  1,759,573 shown sites carry neither (list_inscriptions and canmore_scotland
 *  alone hold 821,000), while 4,874 of the 4,900 curated ones do. This is what
 *  separates a result worth reading from a row of bare names, and the results
 *  are ordered by it: described sites first, bare ones after. */
function hasText(site: SiteData): boolean {
  return Boolean(site.cardDescription?.trim() || site.description?.trim())
}

/** The card's fields, resolved once per site: the colours and the source name
 *  are the same for every query, so the match pass does not build them. */
function toSearchResult(site: SiteData, sourceNameMap: Record<string, string>): SearchResult {
  const category = site.category || 'Unknown'
  const period = site.period || 'Unknown'
  return {
    id: site.id,
    title: site.title,
    category,
    categoryColor: getCategoryColor(category),
    location: site.location,
    period,
    periodStart: site.periodStart,
    periodColor: getPeriodColor(period),
    sourceName: sourceNameMap[site.sourceId] || site.sourceId,
    sourceColor: getSourceColor(site.sourceId),
    sourceId: site.sourceId,
    sourceUrl: site.sourceUrl,
    description: site.description,
    cardDescription: site.cardDescription,
    image: site.image,
    coordinates: site.coordinates,
  }
}

export function useSiteSearch(options: UseSiteSearchOptions): UseSiteSearchReturn {
  const {
    sites,
    sourceNameMap,
    selectedSources,
    selectedCategories,
    allCategories,
    selectedCountries,
    allCountries,
    ageRange,
    searchAllSources,
    applyFiltersToSearch,
    detailsReady,
    requestDetails,
    spatialFilter,
    empireFilter,
  } = options
  const widenToAllSources = options.widenToAllSources ?? false
  const quickLocalSearch = options.quickLocalSearch ?? false

  const [searchQuery, setSearchQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [previewQuery, setPreviewQuery] = useState('')
  const [apiSearchResults, setApiSearchResults] = useState<SiteData[]>([])
  // The query the API last answered (with or without sites); pending while it differs.
  const [apiAnsweredQuery, setApiAnsweredQuery] = useState<string | null>(null)
  // The query whose API search failed (HTTP error, network, no sites list): no answer, not pending.
  const [apiFailure, setApiFailure] = useState<{ query: string; reason: string } | null>(null)
  const apiSearchAbortRef = useRef<AbortController | null>(null)
  // The whole database was searched because the visitor's own sources held no
  // match; the button says so (`allSourcesActive`).
  const [autoAllSources, setAutoAllSources] = useState(false)
  // Which query the automatic widening belongs to, and whether the visitor
  // turned it off. A ref, not state: it only gates the effect below, and
  // `autoAllSources` is what the page reads.
  const autoForRef = useRef<{ query: string | null; dismissed: boolean }>({ query: null, dismissed: false })

  // Fast local feedback must not increase the rate of remote requests.
  useEffect(() => {
    const settled = setTimeout(() => setDebouncedQuery(searchQuery), 200)
    const preview = quickLocalSearch ? setTimeout(() => setPreviewQuery(searchQuery), 40) : undefined
    return () => {
      clearTimeout(settled)
      clearTimeout(preview)
    }
  }, [searchQuery, quickLocalSearch])

  const localQuery = quickLocalSearch
    ? (searchQuery.trim().length >= MIN_LOCAL_PREVIEW ? previewQuery.trim() : '')
    : debouncedQuery
  // Backspacing can restore the debounced query while the preview still
  // describes a different search. Only widen against matching results.
  const settled = !quickLocalSearch || (searchQuery === debouncedQuery && previewQuery === searchQuery)

  // What the search can answer, and from where: the visitor's own sources, or
  // the whole database because they chose it or because nothing matched.
  const detailsPending = !detailsReady && debouncedQuery.trim().length > 0
  useEffect(() => {
    if (detailsPending) requestDetails?.()
  }, [detailsPending, requestDetails])

  const autoActive = autoAllSources && settled
  const allSourcesActive = searchAllSources || autoActive
  const apiFailureReason = settled && allSourcesActive && apiFailure?.query === debouncedQuery.trim() ? apiFailure.reason : null
  const apiFailed = apiFailureReason !== null

  // API search: fetch from backend when the answer comes from every source and
  // the query is long enough
  useEffect(() => {
    if (!settled || !allSourcesActive || debouncedQuery.trim().length < MIN_API_QUERY) {
      setApiSearchResults(prev => prev.length ? [] : prev)
      setApiAnsweredQuery(null)
      setApiFailure(null)
      return
    }

    apiSearchAbortRef.current?.abort()
    const controller = new AbortController()
    apiSearchAbortRef.current = controller

    const query = debouncedQuery.trim()
    const encoded = encodeURIComponent(query)
    setApiFailure(null)
    fetch(`${config.api.baseUrl}/sites/search?q=${encoded}&limit=50`, { signal: controller.signal })
      .then(res => {
        // A 429 from the search limiter or a 5xx carries no sites: no answer
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json()
      })
      .then(data => {
        if (controller.signal.aborted) return
        const parsed: SiteData[] = data.sites.map((s: { id: string; n: string; la: number; lo: number; s: string; t?: string; p?: number; pn?: string; d?: string; cd?: string; c?: string; u?: string }) => ({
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
        setApiSearchResults(parsed)
        setApiAnsweredQuery(query)
      })
      .catch(err => {
        if (controller.signal.aborted || err.name === 'AbortError') return
        console.warn('API search failed:', err)
        setApiSearchResults([])
        setApiFailure({ query, reason: err.message })
      })

    return () => controller.abort()
  }, [allSourcesActive, debouncedQuery, settled])

  // The matches of the loaded sites, in one pass and in one order: the ones of
  // the visitor's own sources, and all of them (the preview while the API is
  // still answering). Split after the match, not before: the source filter is
  // one more predicate on the same site, so a second pass would only cost time.
  const matches = useMemo((): { selected: SiteData[]; all: SiteData[] } => {
    if (!localQuery.trim() || (quickLocalSearch && localQuery.length < MIN_LOCAL_PREVIEW)) return { selected: [], all: [] }
    if (detailsPending) return { selected: [], all: [] }
    // The local preview is no answer to an all-sources query the API failed on
    if (apiFailed) return { selected: [], all: [] }

    let sitesToSearch = sites

    // Apply filters to search results only if "Apply filters" is checked
    if (applyFiltersToSearch) {
      // Apply age range filter
      if (ageRange[0] > -5000 || ageRange[1] < 1500) {
        sitesToSearch = sitesToSearch.filter(site => {
          const year = site.periodStart ?? periodToYear(site.period)
          return year >= ageRange[0] && year <= ageRange[1]
        })
      }
      // Apply category filter
      if (selectedCategories.length < allCategories.length && selectedCategories.length > 0) {
        sitesToSearch = sitesToSearch.filter(site => selectedCategories.includes(site.category))
      }
      // Apply country filter
      if (selectedCountries.length > 0 && selectedCountries.length < allCountries.length) {
        sitesToSearch = sitesToSearch.filter(site => {
          const country = extractCountry(site.location)
          return selectedCountries.includes(country)
        })
      }
    }

    // Apply proximity filter (globe-only)
    if (spatialFilter) {
      const [centerLng, centerLat] = spatialFilter.center
      sitesToSearch = sitesToSearch.filter(site => {
        const [siteLng, siteLat] = site.coordinates
        const distance = haversineDistance(centerLat, centerLng, siteLat, siteLng)
        return distance <= spatialFilter.radius
      })
    }

    // Apply empire filter (globe-only)
    if (empireFilter && empireFilter.visibleEmpireIds.size > 0) {
      const activeEmpirePolygons: EmpirePolygonData[] = []
      for (const empireId of empireFilter.visibleEmpireIds) {
        const currentYear = empireFilter.empireSliderYears[empireId]
        if (currentYear !== undefined) {
          const polygonData = empireFilter.empirePolygons.get(`${empireId}:${currentYear}`)
          if (polygonData) {
            activeEmpirePolygons.push(polygonData)
          }
        }
      }

      if (activeEmpirePolygons.length > 0) {
        sitesToSearch = sitesToSearch.filter(site => {
          const siteYear = site.periodStart ?? periodToYear(site.period)
          for (const empireData of activeEmpirePolygons) {
            if (siteYear > empireData.year) {
              continue
            }
            if (isSiteInEmpirePolygons(site.coordinates, [empireData])) {
              return true
            }
          }
          return false
        })
      }
    }

    const query = normalizeForSearch(localQuery)
    // Spaceless variants for matching "göbekli tepe" → "gobeklitepe"
    const querySpaceless = query.replace(/ /g, '')
    // Word by word, for a query of two words or more: every word starts a word
    // of the name (or an alternative name) or of the location. One word alone
    // is what the phrase match already does.
    const words = searchWords(query)
    const byWords = words.length >= 2
    // The first matching rule gives the score. Filtering and ranking use
    // the same prepared fields, including the spaceless variants of names.
    const matchScore = (text: SiteWords): number => {
      if (text.title === query) return 100
      if (text.titleSpaceless === querySpaceless) return 95
      if (text.title.startsWith(query)) return 80
      if (text.title.includes(query)) return 60
      if (text.titleSpaceless.includes(querySpaceless)) return 55
      if (text.aliases?.some(a => a.name.includes(query) || a.spaceless.includes(querySpaceless))) return 50
      if (byWords && words.every(w => startsName(text, w))) return 45
      if (text.place.includes(query)) return 40
      if (byWords && words.every(w => startsName(text, w) || startsAWord(text.place, w))) return 35
      if (text.description.includes(query)) return 20
      return 0
    }
    // Last, a mistyped word: every word found as above, or - from four letters
    // on - close enough to a word of the name ("baalk" -> Baalbek, "gize, egy"
    // -> Giza in Egypt). Only for a query nothing matched as typed: a typo
    // never outranks an exact match, and checking every site for one doubled
    // the time a search takes (1366x768, CPU x4, 2026-09-26: 111 -> 237 ms).
    const typoTrigrams = words.map(w => (w.length >= TYPO_MIN_LENGTH ? trigrams(w) : null))
    const byTypos = typoTrigrams.some(t => t !== null)
    const wordsWithTypos = (text: SiteWords) => {
      return words.every((w, i) => {
        if (startsName(text, w) || startsAWord(text.place, w)) return true
        const typed = typoTrigrams[i]
        return typed !== null && nameTrigrams(text).some(t => trigramSimilarity(typed, t) >= TYPO_SIMILARITY)
      })
    }

    const found: { site: SiteData; score: number; text: boolean }[] = []
    for (const site of sitesToSearch) {
      const score = matchScore(siteWords(site))
      if (score) found.push({ site, score, text: hasText(site) })
    }
    if (found.length === 0 && byTypos) {
      for (const site of sitesToSearch) {
        if (wordsWithTypos(siteWords(site))) found.push({ site, score: 10, text: hasText(site) })
      }
    }
    const matchingSites = found
      // Good results first: a site the card can say something about, then how
      // well it matched. The API orders its answer the same way, so a query
      // that widens to the whole database reads the same as one that does not.
      .sort((a, b) => (b.text ? 1 : 0) - (a.text ? 1 : 0) || b.score - a.score)
      .map(({ site }) => site)

    return {
      selected: matchingSites.filter(site => selectedSources.includes(site.sourceId)),
      all: matchingSites,
    }
  }, [localQuery, quickLocalSearch, detailsPending, apiFailed, sites, selectedSources, applyFiltersToSearch, ageRange, selectedCategories, allCategories, selectedCountries, allCountries, spatialFilter, empireFilter])

  // Nothing in the visitor's own sources: answer from the whole database
  // instead of showing an empty page, and say so on the button. The decision
  // belongs to one query and is forgotten with the next one, so a new search
  // widens again; a dismissal holds for the query it was made for.
  useEffect(() => {
    if (!settled) {
      setAutoAllSources(false)
      return
    }
    const q = debouncedQuery.trim()
    if (autoForRef.current.query !== q) {
      autoForRef.current = { query: q, dismissed: false }
      setAutoAllSources(false)
    }
    if (!widenToAllSources || searchAllSources || autoForRef.current.dismissed) return
    if (q.length < MIN_API_QUERY || detailsPending || apiFailed) return
    // The visitor's own sources have the match: there is nothing to widen
    if (matches.selected.length > 0) return
    setAutoAllSources(true)
  }, [debouncedQuery, settled, widenToAllSources, searchAllSources, detailsPending, apiFailed, matches.selected])

  const dismissAutoAllSources = useCallback(() => {
    autoForRef.current = { ...autoForRef.current, dismissed: true }
    setAutoAllSources(false)
  }, [])

  // What the visitor reads: the API's answer when the whole database was
  // searched and it has one, else the matches of the loaded sites — of the
  // visitor's own sources, or of all of them while the API is still answering.
  const resultSites = allSourcesActive && settled && apiAnsweredQuery === debouncedQuery.trim() && apiSearchResults.length > 0
    ? apiSearchResults
    : (allSourcesActive ? matches.all : matches.selected)
  const searchResults = useMemo(() => (
    resultSites.slice(0, 100).map(site => toSearchResult(site, sourceNameMap))
  ), [resultSites, sourceNameMap])

  // Handle search result selection — resolves site data and calls the provided click handler
  const handleSearchResultSelect = async (siteId: string, openPopup: boolean, onSiteClick: (site: SiteData) => void) => {
    let site = sites.find(s => s.id === siteId)

    if (!site) {
      site = apiSearchResults.find(s => s.id === siteId)
      if (!site) {
        try {
          const res = await fetch(`${config.api.baseUrl}/sites/${siteId}`)
          if (res.ok) {
            const detail = await res.json()
            site = apiDetailToSiteData(detail)
          }
        } catch { /* site stays undefined */ }
      }
    }

    if (!site) return

    if (openPopup) {
      onSiteClick(site)
    }
  }

  const apiPending = allSourcesActive && debouncedQuery.trim().length >= MIN_API_QUERY && apiAnsweredQuery !== debouncedQuery.trim() && !apiFailed
  const previewPending = !settled && (localQuery !== searchQuery.trim() ||
    (localQuery.length >= MIN_API_QUERY && (searchAllSources || (widenToAllSources && !matches.selected.length))))
  const isSearching = detailsPending || (settled && apiPending) || previewPending
  const searchError = apiFailed ? `All-sources search failed (${apiFailureReason}). Try again.` : null

  // One `search` event per query the user actually settled on (1.2 s without
  // further typing), with the result count; `search_empty` on top when
  // nothing matched — the clearest "did not find it" signal we have.
  // The count is read through a ref, not a dep: results keep changing while data
  // loads, and every change would restart the timer and swallow the event. While
  // details or API results are pending there is no count to report; the timer
  // starts once `isSearching` turns false. A failed API search has no count either.
  const trackedQueryRef = useRef('')
  const resultCountRef = useRef(0)
  resultCountRef.current = searchResults.length
  useEffect(() => {
    const q = debouncedQuery.trim()
    if (!settled || isSearching || apiFailed || q.length < 2 || trackedQueryRef.current === q) return
    const timer = setTimeout(() => {
      trackedQueryRef.current = q
      const results = resultCountRef.current
      const props = { q: searchTerm(q), chars: q.length, results, context: pageType(window.location.pathname) }
      track('search', props)
      if (results === 0) track('search_empty', props)
    }, 1200)
    return () => clearTimeout(timer)
  }, [debouncedQuery, settled, isSearching, apiFailed])

  return {
    searchQuery,
    setSearchQuery,
    debouncedQuery,
    searchResults,
    apiSearchResults,
    isSearching,
    searchError,
    allSourcesActive,
    autoAllSources: autoActive,
    dismissAutoAllSources,
    handleSearchResultSelect,
  }
}
