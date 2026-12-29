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

// Each edit has its own identity, even when backspace restores the same text.
interface SearchInput {
  query: string
}

type ApiAnswer =
  | { input: SearchInput; status: 'answered'; sites: SiteData[] }
  | { input: SearchInput; status: 'failed'; reason: string }

const NO_SITES: SiteData[] = []

function useApiSearch(input: SearchInput | null): ApiAnswer | null {
  const [answer, setAnswer] = useState<ApiAnswer | null>(null)

  useEffect(() => {
    if (!input) {
      setAnswer(null)
      return
    }

    const controller = new AbortController()
    const encoded = encodeURIComponent(input.query.trim())
    fetch(`${config.api.baseUrl}/sites/search?q=${encoded}&limit=50`, { signal: controller.signal })
      .then(res => {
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
        setAnswer({ input, status: 'answered', sites: parsed })
      })
      .catch(err => {
        if (controller.signal.aborted) return
        console.warn('API search failed:', err)
        setAnswer({ input, status: 'failed', reason: err.message })
      })
    return () => controller.abort()
  }, [input])

  return answer?.input === input ? answer : null
}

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

  const [input, setInput] = useState<SearchInput>({ query: '' })
  const setSearchQuery = useCallback((query: string) => {
    setInput(previous => previous.query === query ? previous : { query })
  }, [])
  const [debouncedInput, setDebouncedInput] = useState(input)
  const [previewQuery, setPreviewQuery] = useState('')
  const searchQuery = input.query
  const debouncedQuery = debouncedInput.query
  const query = searchQuery.trim()

  // Fast local feedback must not increase the rate of remote requests.
  useEffect(() => {
    const settled = setTimeout(() => setDebouncedInput(input), 200)
    const preview = quickLocalSearch ? setTimeout(() => setPreviewQuery(input.query), 40) : undefined
    return () => {
      clearTimeout(settled)
      clearTimeout(preview)
    }
  }, [input, quickLocalSearch])

  const settled = input === debouncedInput
  const localQuery = quickLocalSearch
    ? (query.length >= MIN_LOCAL_PREVIEW ? previewQuery.trim() : '')
    : (settled ? debouncedQuery : '')

  const detailsPending = !detailsReady && query.length > 0 && debouncedQuery.trim().length > 0
  useEffect(() => {
    if (detailsPending) requestDetails?.()
  }, [detailsPending, requestDetails])

  // The matches of the loaded sites, in one pass and in one order: the ones of
  // the visitor's own sources, and all of them (the preview while the API is
  // still answering). Split after the match, not before: the source filter is
  // one more predicate on the same site, so a second pass would only cost time.
  const matches = useMemo((): { selected: SiteData[]; all: SiteData[] } => {
    if (!localQuery.trim() || (quickLocalSearch && localQuery.length < MIN_LOCAL_PREVIEW)) return { selected: [], all: [] }
    if (detailsPending) return { selected: [], all: [] }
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
  }, [localQuery, quickLocalSearch, detailsPending, sites, selectedSources, applyFiltersToSearch, ageRange, selectedCategories, allCategories, selectedCountries, allCountries, spatialFilter, empireFilter])

  // The chip acts on the term in the field, including during local preview.
  // Only a different settled query forgets a dismissal.
  const [dismissedQuery, setDismissedQuery] = useState<string | null>(null)
  const dismissAutoAllSources = useCallback(() => setDismissedQuery(query), [query])
  useEffect(() => {
    if (settled && dismissedQuery !== query) setDismissedQuery(null)
  }, [settled, dismissedQuery, query])

  // Newly loaded sources can answer a previously widened query.
  const longEnough = query.length >= MIN_API_QUERY
  const shouldWiden = widenToAllSources && !searchAllSources && dismissedQuery !== query
    && longEnough && !detailsPending && matches.selected.length === 0
  const autoActive = settled && shouldWiden
  const allSourcesActive = searchAllSources || autoActive
  const request = settled && allSourcesActive && longEnough ? input : null
  const answer = useApiSearch(request)
  const apiFailed = answer?.status === 'failed'
  const apiSearchResults = !detailsPending && answer?.status === 'answered' ? answer.sites : NO_SITES

  // A local preview is never a final answer to a failed all-sources query.
  const localSites = allSourcesActive ? matches.all : matches.selected
  const resultSites = apiFailed ? NO_SITES : (apiSearchResults.length ? apiSearchResults : localSites)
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

  const apiPending = request !== null && answer === null
  const previewPending = !settled && (quickLocalSearch
    ? query.length >= MIN_LOCAL_PREVIEW && (localQuery !== query || (longEnough && searchAllSources) || shouldWiden)
    : query.length > 0)
  const isSearching = detailsPending || apiPending || previewPending
  const searchError = apiFailed ? `All-sources search failed (${answer.reason}). Try again.` : null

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
