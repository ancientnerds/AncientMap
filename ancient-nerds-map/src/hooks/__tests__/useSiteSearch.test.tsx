/**
 * The globe starts without site descriptions, so a query typed (or set by a
 * focus link) before the details arrive must not answer from half the data:
 * no results, "searching" instead, and no `search` / `search_empty` event with
 * an understated count. Once the details are in, the search answers and the
 * event is sent once, with the real count.
 *
 * `isSearching` also covers the "All sources" API search; it must end when the
 * API has answered, also when the answer is empty (otherwise the globe's
 * results header would read "Searching..." forever).
 *
 * With `widenToAllSources` a query the visitor's own sources cannot answer at
 * all is answered from the whole database, and the results are ordered
 * described sites first: production 2026-10-04 holds 1,595,613 sites with no
 * text at all, and "great zimbabwe" answered with bare names first.
 *
 * @vitest-environment jsdom
 */

import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { matchesGlobeSearch, useSiteSearch, type UseSiteSearchOptions, type UseSiteSearchReturn } from '../useSiteSearch'
import type { SiteData } from '../../data/sites'
import * as searchUtils from '../../utils/searchUtils'

const { track } = vi.hoisted(() => ({ track: vi.fn() }))
vi.mock('../../analytics', () => ({
  track,
  pageType: () => 'globe',
  searchTerm: (q: string) => q,
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const TEMPLE: SiteData = {
  id: 'a',
  title: 'Alpha',
  location: 'Greece',
  category: 'Temple',
  period: 'Iron Age',
  periodStart: -500,
  description: '',
  sourceId: 'ancient_nerds',
  coordinates: [20, 10],
}

const baseOptions = (sites: SiteData[], extra: Partial<UseSiteSearchOptions> = {}): UseSiteSearchOptions => ({
  sites,
  sourceNameMap: {},
  selectedSources: ['ancient_nerds'],
  selectedCategories: [],
  allCategories: [],
  selectedCountries: [],
  allCountries: [],
  ageRange: [-5000, 1500],
  searchAllSources: false,
  applyFiltersToSearch: true,
  detailsReady: true,
  ...extra,
})

let root: Root | null = null
let latest: UseSiteSearchReturn | null = null

function Harness({ options }: { options: UseSiteSearchOptions }) {
  latest = useSiteSearch(options)
  return null
}

function render(options: UseSiteSearchOptions) {
  act(() => {
    root!.render(<Harness options={options} />)
  })
}

function type(query: string) {
  act(() => latest!.setSearchQuery(query))
  act(() => { vi.advanceTimersByTime(200) }) // debounce
}

beforeEach(() => {
  vi.useFakeTimers()
  track.mockClear()
  root = createRoot(document.createElement('div'))
})

afterEach(() => {
  act(() => root!.unmount())
  root = null
  latest = null
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('useSiteSearch while the site details are pending', () => {
  it('requests missing details only when a nonempty search survives the debounce', () => {
    const requestDetails = vi.fn()
    const options = baseOptions([TEMPLE], { detailsReady: false, requestDetails })
    render(options)
    type('  ')
    act(() => latest!.setSearchQuery('hill'))
    act(() => { vi.advanceTimersByTime(199) })
    expect(requestDetails).not.toHaveBeenCalled()
    act(() => { vi.advanceTimersByTime(1) })
    expect(requestDetails).toHaveBeenCalledTimes(1)
    type('hills')
    expect(requestDetails).toHaveBeenCalledTimes(1)
    render({ ...options, detailsReady: true, sites: [{ ...TEMPLE, description: 'Seven hills' }] })
    expect(latest!.searchResults.map(r => r.id)).toEqual(['a'])
    type('alpha')
    expect(requestDetails).toHaveBeenCalledTimes(1)
  })

  it('does not request another payload for a focus link or an offline start with full records', () => {
    const requestDetails = vi.fn()
    render(baseOptions([{ ...TEMPLE, description: 'Seven hills' }], { requestDetails }))
    type('hills')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['a'])
    expect(requestDetails).not.toHaveBeenCalled()
  })

  it('answers nothing, reports searching, and sends no search event', () => {
    render(baseOptions([TEMPLE], { detailsReady: false }))
    type('hill')

    expect(latest!.searchResults).toEqual([])
    expect(latest!.isSearching).toBe(true)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(track).not.toHaveBeenCalled()
  })

  it('answers from the details once they arrive and sends one event with the real count', () => {
    render(baseOptions([TEMPLE], { detailsReady: false }))
    type('hill')
    act(() => { vi.advanceTimersByTime(2000) })

    const withDetails = { ...TEMPLE, description: 'A temple on a hill' }
    render(baseOptions([withDetails], { detailsReady: true }))

    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults.map(r => r.id)).toEqual(['a'])
    act(() => { vi.advanceTimersByTime(1200) })
    expect(track).toHaveBeenCalledTimes(1)
    expect(track).toHaveBeenCalledWith('search', expect.objectContaining({ q: 'hill', results: 1 }))
  })

  it('without a query nothing is pending', () => {
    render(baseOptions([TEMPLE], { detailsReady: false }))
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults).toEqual([])
  })

  it('searches at once when the details are there from the start', () => {
    render(baseOptions([{ ...TEMPLE, description: 'A temple on a hill' }]))
    type('hill')
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults.map(r => r.id)).toEqual(['a'])
  })
})

describe('useSiteSearch local text', () => {
  it('shares prepared text with the globe dot filter while keeping its substring-only matches', () => {
    const normalize = vi.spyOn(searchUtils, 'normalizeForSearch')
    const site = { ...TEMPLE, title: 'Göbekli Tepe', altNames: ['Potbelly Hill'], description: 'Neolithic sanctuary' }
    render(baseOptions([site]))
    type('neolithic')
    expect(matchesGlobeSearch(site, 'gobekli')).toBe(true)
    expect(matchesGlobeSearch(site, 'potbelly')).toBe(true)
    expect(matchesGlobeSearch(site, 'greece')).toBe(true)
    expect(matchesGlobeSearch(site, 'neolithic')).toBe(true)
    expect(matchesGlobeSearch(site, 'gobeklitepe')).toBe(false)
    expect(matchesGlobeSearch(site, 'hill greece')).toBe(false)
    expect(normalize.mock.calls.filter(([text]) => text === site.description)).toHaveLength(1)
  })

  it('prepares searchable fields only for a real query and reuses them across queries', () => {
    const normalize = vi.spyOn(searchUtils, 'normalizeForSearch')
    const site = { ...TEMPLE, title: 'Göbekli Tepe', altNames: ['Potbelly Hill'], description: 'Neolithic sanctuary' }
    const options = baseOptions([site])
    render(options)
    render({ ...options, detailsReady: false })
    type('sanctuary')
    expect(normalize).not.toHaveBeenCalled()

    render(options)
    for (const q of ['potbellyhill', 'gobeklitepe', 'neolithic', 'gobekli greece']) {
      type(q)
      expect(latest!.searchResults.map(r => r.id)).toEqual(['a'])
    }
    for (const value of [site.title, site.altNames[0], site.location, site.description]) {
      expect(normalize.mock.calls.filter(([text]) => text === value), value).toHaveLength(1)
    }
  })

  it('refreshes details assigned to the same globe site and drops removed descriptions', () => {
    const site: SiteData = { ...TEMPLE, description: 'Old burial ground' }
    const options = baseOptions([site])
    render(options)
    type('burial')
    expect(latest!.searchResults).toHaveLength(1)
    render({ ...options, detailsReady: false })
    Object.assign(site, { description: 'Élite palace', altNames: ['Knossós Court'] })
    render(options)
    expect(latest!.searchResults).toEqual([])
    type('elite')
    expect(latest!.searchResults[0]?.description).toBe('Élite palace')
    type('knossoscourt')
    expect(latest!.searchResults).toHaveLength(1)
    site.description = ''
    type('palace')
    expect(latest!.searchResults).toEqual([])
  })

  it('invalidates word and typo matches when aliases, title or location change in place', () => {
    const site = { ...TEMPLE, altNames: ['Baalbek'] }
    render(baseOptions([site]))
    type('baalk')
    expect(latest!.searchResults).toHaveLength(1)
    site.altNames[0] = 'Giza'
    type('baalk, greece')
    expect(latest!.searchResults).toEqual([])
    type('gize, greece')
    expect(latest!.searchResults).toHaveLength(1)
    site.title = 'Citadel'
    site.location = 'Egypt'
    type('citadel, egypt')
    expect(latest!.searchResults).toHaveLength(1)
    site.altNames.length = 0
    type('gize')
    expect(latest!.searchResults).toEqual([])
  })

  it('ranks names, spaceless aliases, places and descriptions independently, including non-Latin names', () => {
    render(baseOptions([
      { ...TEMPLE, id: 'description', description: 'A site near Giza' },
      { ...TEMPLE, id: 'place', location: 'Giza', cardDescription: 'A site' },
      { ...TEMPLE, id: 'alias', altNames: ['Gí za', 'الجيزة'], cardDescription: 'A site' },
      { ...TEMPLE, id: 'name', title: 'Gíza', cardDescription: 'A site' },
      { ...TEMPLE, id: 'bare', title: 'Giza' },
    ]))
    type('giza')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['name', 'alias', 'place', 'description', 'bare'])
    type('الجيزة')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['alias'])
  })
})

describe('useSiteSearch with "All sources"', () => {
  it('stops searching when the API answers with no sites', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ sites: [] }), { status: 200 })))
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    type('zzzz')
    expect(latest!.isSearching).toBe(true)

    // Let the mocked fetch -> json -> setState chain settle (microtasks only).
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.isSearching).toBe(false)
    act(() => { vi.advanceTimersByTime(1200) })
    expect(track).toHaveBeenCalledWith('search_empty', expect.objectContaining({ q: 'zzzz', results: 0 }))
  })

  // A 429 from the search limiter (20/min per IP), a 5xx or a network error is
  // no answer: not a finished search with the local preview as its result, and
  // no `search` / `search_empty` event for it.
  it.each([
    ['a rate-limited request', () => new Response(JSON.stringify({ detail: 'Too many requests' }), { status: 429 }), 'HTTP 429'],
    ['a server error', () => new Response('boom', { status: 502 }), 'HTTP 502'],
    ['a network error', () => { throw new TypeError('Failed to fetch') }, 'Failed to fetch'],
  ])('reports %s as a failed search, not as an answer', async (_what, respond, reason) => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => respond()))
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    type('alpha')
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toBe(`All-sources search failed (${reason}). Try again.`)
    expect(latest!.searchResults).toEqual([]) // not the local preview (Alpha) as the final answer
    act(() => { vi.advanceTimersByTime(5000) })
    expect(track).not.toHaveBeenCalled()
  })

  it('a new query after a failed one searches again and clears the error', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('{}', { status: 429 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ sites: [] }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    type('alph')
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.searchError).not.toBe(null)
    type('alpha')
    expect(latest!.searchError).toBe(null)
    expect(latest!.isSearching).toBe(true)
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toBe(null)
  })

  it('treats a 200 without a sites list as a failure (no silent empty answer)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'x' }), { status: 200 })))
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    type('zzzz')
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toMatch(/^All-sources search failed \(/)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(track).not.toHaveBeenCalled()
  })

  it('is searching again when "All sources" is switched off and on for the same query', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => new Response(JSON.stringify({ sites: [] }), { status: 200 })))
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    type('zzzz')
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })
    expect(latest!.isSearching).toBe(false)

    render(baseOptions([TEMPLE], { searchAllSources: false }))
    render(baseOptions([TEMPLE], { searchAllSources: true }))
    expect(latest!.isSearching).toBe(true)
  })
})

describe('useSiteSearch request lifecycle', () => {
  const globe = baseOptions([TEMPLE], { searchAllSources: true })
  const page = baseOptions([TEMPLE], { quickLocalSearch: true, widenToAllSources: true })
  const athens = { id: 'outside', n: 'Athens', s: 'other', la: 38, lo: 23, c: 'Greece', t: 'Temple', p: -400 }
  const empireFilter: UseSiteSearchOptions['empireFilter'] = {
    visibleEmpireIds: new Set(['test']),
    empireSliderYears: { test: 100 },
    empirePolygons: new Map([['test:100', {
      empireId: 'test', year: 100, bbox: [21, 37, 25, 40],
      features: [{ geometry: { type: 'Polygon', coordinates: [[[21, 37], [25, 37], [25, 40], [21, 40], [21, 37]]] } }],
    }]]),
  }
  const requests: { signal: AbortSignal; resolve: (response: Response) => void; reject: (error: Error) => void }[] = []

  beforeEach(() => {
    requests.length = 0
    // Let even a cancelled request complete, so each assertion controls the response order.
    vi.stubGlobal('fetch', vi.fn((_url: string, { signal }: { signal: AbortSignal }) =>
      new Promise<Response>((resolve, reject) => requests.push({ signal, resolve, reject }))))
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })

  const answer = (index: number, sites: unknown[]) =>
    act(async () => requests[index].resolve(Response.json({ sites })))
  const fail = (index: number) => act(async () => requests[index].resolve(new Response('', { status: 502 })))

  it('keeps a local description match when a successful name search finds no sites', async () => {
    render({ ...globe, sites: [{ ...TEMPLE, description: 'A burial ground' }] })
    type('burial')
    expect(latest!.isSearching).toBe(true)
    expect(latest!.searchResults.map(site => site.id)).toEqual([TEMPLE.id])
    await answer(0, [])
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toBeNull()
    expect(latest!.searchResults.map(site => site.id)).toEqual([TEMPLE.id])
  })

  it('resolves both kinds of displayed globe result without a detail lookup', async () => {
    const onSiteClick = vi.fn()
    render(globe)
    type('alpha')
    await latest!.handleSearchResultSelect(latest!.searchResults[0].id, false, onSiteClick)
    expect(onSiteClick).not.toHaveBeenCalled()
    await latest!.handleSearchResultSelect(latest!.searchResults[0].id, true, onSiteClick)
    expect(onSiteClick).toHaveBeenLastCalledWith(TEMPLE)
    await answer(0, [{ ...athens, n: 'Alpha Hill' }])
    await latest!.handleSearchResultSelect(latest!.searchResults[0].id, true, onSiteClick)
    expect(onSiteClick).toHaveBeenLastCalledWith(expect.objectContaining({ id: athens.id }))
    expect(requests).toHaveLength(1)
  })

  it.each<[string, Partial<UseSiteSearchOptions>]>([
    ['categories', { allCategories: ['Temple'], selectedCategories: [] }],
    ['countries', { allCountries: ['Greece'], selectedCountries: [] }],
  ])('honours None for %s whenever the filter has choices', (_name, filters) => {
    const options = baseOptions([TEMPLE], filters)
    render(options)
    type('alpha')
    expect(latest!.searchResults).toEqual([])
    render({ ...options, applyFiltersToSearch: false })
    expect(latest!.searchResults).toHaveLength(1)
  })

  it.each<[string, Partial<UseSiteSearchOptions>, Partial<typeof athens>]>([
    ['age', { ageRange: [-500, -300] }, { p: 100 }],
    ['country', { selectedCountries: ['Greece'], allCountries: ['Greece', 'France'] }, { c: 'France' }],
    ['category', { selectedCategories: ['Temple'], allCategories: ['Temple', 'Fort'] }, { t: 'Fort' }],
    ['proximity', { applyFiltersToSearch: false, spatialFilter: { center: [23, 38], radius: 5 } }, { lo: 25 }],
    ['empire boundary', { applyFiltersToSearch: false, empireFilter }, { lo: 19 }],
    ['empire year', { applyFiltersToSearch: false, empireFilter }, { p: 200 }],
  ])('keeps the active %s filter when the API answers and reuses the answer if removed', async (_name, filters, outside) => {
    render(globe)
    type('athens')
    render({ ...globe, ...filters })
    await answer(0, [athens, { ...athens, ...outside, id: 'excluded' }])
    expect(latest!.searchResults.map(site => site.id)).toEqual([athens.id])
    render(globe)
    expect(latest!.searchResults.map(site => site.id)).toEqual([athens.id, 'excluded'])
    expect(requests).toHaveLength(1)
  })

  it.each<[string, Partial<UseSiteSearchOptions>]>([
    ['age interval', { ageRange: [-500, 500] }],
    ['empire date', { empireFilter }],
  ])('does not place undated local sites in year zero for an active %s', (_name, filters) => {
    const undated: SiteData = { ...TEMPLE, periodStart: null, period: 'Unknown', coordinates: [23, 38] }
    const options = baseOptions([undated])
    render(options)
    type('alpha')
    expect(latest!.searchResults).toHaveLength(1)
    render({ ...options, ...filters })
    expect(latest!.searchResults).toEqual([])
  })

  it('drops the previous API rows when the globe starts another search', async () => {
    render(globe)
    type('athens')
    await answer(0, [athens])
    type('rome')
    expect(latest!.apiSearchResults).toEqual([])
    expect(latest!.isSearching).toBe(true)
  })

  it.each(['pending', 'failed'])('waits for a fresh answer on A → B (%s) → A', async middle => {
    render(globe)
    type('athens')
    await answer(0, [athens])
    type('rome')
    if (middle === 'failed') await fail(1)
    type('athens')
    expect(latest!.isSearching).toBe(true)
    expect(latest!.searchError).toBeNull()
    expect(latest!.searchResults).toEqual([])
    act(() => { vi.advanceTimersByTime(1200) })
    expect(track).not.toHaveBeenCalled()
    await answer(2, [{ ...athens, id: 'fresh' }])
    if (middle === 'pending') await answer(1, [])
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults.map(site => site.id)).toEqual(['fresh'])
  })

  it('cancels a globe request as soon as the field is cleared, even before debounce', async () => {
    render(globe)
    type('athens')
    act(() => latest!.setSearchQuery(''))
    await answer(0, [athens])
    expect(requests[0].signal.aborted).toBe(true)
    expect(latest!.isSearching).toBe(false)
    expect(latest!.apiSearchResults).toEqual([])
    expect(latest!.searchResults).toEqual([])
  })

  it('cancels a pending globe analytics event at the next keystroke', async () => {
    render(globe)
    type('athens')
    await answer(0, [])
    act(() => { vi.advanceTimersByTime(1100) })
    act(() => latest!.setSearchQuery('athens greece'))
    act(() => { vi.advanceTimersByTime(100) })
    expect(track).not.toHaveBeenCalled()
  })

  it('hides the old globe failure as soon as the user edits the term', async () => {
    render(globe)
    type('athens')
    await fail(0)
    expect(latest!.searchError).toContain('HTTP 502')
    act(() => latest!.setSearchQuery('rome'))
    expect(latest!.searchError).toBeNull()
    expect(latest!.isSearching).toBe(true)
  })

  it('keeps an early API answer hidden until globe details are ready', async () => {
    render({ ...globe, detailsReady: false })
    type('athens')
    await answer(0, [athens])
    expect(latest!.isSearching).toBe(true)
    expect(latest!.searchResults).toEqual([])
    render(globe)
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults.map(site => site.id)).toEqual([athens.id])
    expect(requests).toHaveLength(1)
  })

  it('debounces a second run even when backspace restores the previous term', () => {
    render(page)
    type('athens')
    act(() => latest!.setSearchQuery('athens!'))
    act(() => { vi.advanceTimersByTime(75) })
    act(() => latest!.setSearchQuery('athens'))
    act(() => { vi.advanceTimersByTime(199) })
    expect(requests).toHaveLength(1)
    act(() => { vi.advanceTimersByTime(1) })
    expect(requests).toHaveLength(2)
  })

  it('honours switching off All sources for the term in the field during preview', () => {
    render({ ...page, searchAllSources: true })
    act(() => latest!.setSearchQuery('athens'))
    act(() => { vi.advanceTimersByTime(75) })
    // SearchPage.toggleAllSources updates the option and dismisses automatic widening.
    act(() => {
      root!.render(<Harness options={page} />)
      latest!.dismissAutoAllSources()
    })
    act(() => { vi.advanceTimersByTime(125) })
    expect(latest!.allSourcesActive).toBe(false)
    expect(requests).toHaveLength(0)
    type('rome')
    expect(latest!.autoAllSources).toBe(true)
    expect(requests).toHaveLength(1)
  })

  it.each(['pending', 'failed', 'answered'])('ends automatic widening when a selected source loads (%s)', async status => {
    const options = { ...page, selectedSources: ['ancient_nerds', 'new'] }
    render(options)
    type('athens')
    if (status === 'failed') await fail(0)
    if (status === 'answered') await answer(0, [athens])
    render({ ...options, sites: [TEMPLE, { ...TEMPLE, id: 'local', sourceId: 'new', title: 'Athens' }] })
    if (status === 'pending') await answer(0, [athens])
    expect(latest!.autoAllSources).toBe(false)
    expect(latest!.allSourcesActive).toBe(false)
    expect(latest!.searchError).toBeNull()
    expect(latest!.searchResults.map(site => site.id)).toEqual(['local'])
  })

  it('reports an interrupted response unless this hook cancelled the request', async () => {
    render(globe)
    type('athens')
    await act(async () => requests[0].reject(new DOMException('Response interrupted', 'AbortError')))
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toContain('Response interrupted')
    act(() => { vi.advanceTimersByTime(1200) })
    expect(track).not.toHaveBeenCalled()
  })

  it('retries the same failed term using the globe checkbox and ignores a retired rejection', async () => {
    render(globe)
    type('athens')
    await fail(0)
    const off = { ...globe, searchAllSources: false }
    render(off)
    expect(latest!.searchError).toBeNull()
    render(globe)
    expect(latest!.isSearching).toBe(true)
    render(off)
    render(globe)
    await answer(2, [athens])
    await act(async () => requests[1].reject(new Error('late error')))
    expect(latest!.searchResults.map(site => site.id)).toEqual([athens.id])
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchError).toBeNull()
  })
})

describe('useSiteSearch word by word', () => {
  const site = (id: string, title: string, location: string): SiteData => ({ ...TEMPLE, id, title, location })
  const VALLEY = site('valley', 'Valley of the Kings', 'Egypt')
  const GIZA = site('giza', 'Great Pyramid of Giza', 'Egypt')
  const COLLIERY = site('colliery', 'Afan Valley, Upper Workings', 'Wales')

  it('finds the Valley of the Kings for the queries visitors typed (Umami, 2026-09-17..25)', () => {
    render(baseOptions([VALLEY, GIZA, COLLIERY]))
    for (const q of ['the valley of kings', 'the valley of kings, egypt', 'valley kings']) {
      type(q)
      expect(latest!.searchResults.map(r => r.id)).toEqual(['valley'])
    }
  })

  it('lets a word name the place, ranked below a name that holds every word', () => {
    const giza2 = site('giza2', 'Giza Plateau Egypt', 'Egypt')
    render(baseOptions([GIZA, giza2]))
    type('giza, egypt')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['giza2', 'giza'])
  })

  it('needs a word to start a word: "kings" is not in "workings"', () => {
    render(baseOptions([COLLIERY]))
    type('valley kings')
    expect(latest!.searchResults).toEqual([])
  })
})

describe('useSiteSearch with a typo', () => {
  const site = (id: string, title: string, location: string): SiteData => ({ ...TEMPLE, id, title, location })
  const BAALBEK = site('baalbek', 'Baalbek', 'Lebanon')
  const GIZA = site('giza', 'Giza Necropolis', 'Egypt')
  const CRETE = site('knossos', 'Knossos', 'Crete, Greece')

  it('finds a name one letter off, as the visitors of 2026-09-17..26 typed it', () => {
    render(baseOptions([BAALBEK, GIZA, CRETE]))
    type('baalk')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['baalbek'])
    type('gize, egy')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['giza'])
  })

  it('looks for typos only when nothing matched as typed', () => {
    // A typo never outranks an exact match, and checking every site for one
    // doubled the time a search takes
    const exact = site('gizeh', 'Gize Plateau', 'Egypt')
    render(baseOptions([GIZA, exact]))
    type('gize')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['gizeh'])
  })

  it('leaves a word too far off, and a short one, unmatched', () => {
    render(baseOptions([BAALBEK, GIZA, CRETE]))
    type('notswa')
    expect(latest!.searchResults).toEqual([])
    type('gix')
    expect(latest!.searchResults).toEqual([])
  })
})

// The order the visitor reads. Production 2026-10-04: 1,595,613 of the 1,759,573
// shown sites carry neither a card description nor a description, so "how well it
// matched" alone put bare names from the big gazetteers first.
describe('useSiteSearch orders described sites before bare ones', () => {
  const site = (id: string, title: string, text: Partial<SiteData> = {}): SiteData =>
    ({ ...TEMPLE, id, title, ...text })

  it('puts a described site before a better-matching bare one', () => {
    // "Great Zimbabwe" bare (geonames) and described (wikidata), as production
    // returned them on 2026-10-04 - the sources are the same one here, only
    // the text differs, which is what the order reads
    const bare = site('bare', 'Great Zimbabwe')
    const described = site('described', 'Great Zimbabwe Ruins National', {
      description: 'Ruined city in the south-eastern hills of Zimbabwe',
    })
    render(baseOptions([bare, described]))
    type('great zimbabwe')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['described', 'bare'])
  })

  it('keeps the match order inside the described sites', () => {
    const bare = site('bare', 'Alpha of the South')
    const exact = site('exact', 'Alpha', { description: 'A temple on a hill' })
    const starts = site('starts', 'Alpha North Gate', { cardDescription: 'A gate' })
    render(baseOptions([bare, exact, starts]))
    type('alpha')
    // "Alpha" (score 100) before "Alpha North Gate" (80) before the bare one
    expect(latest!.searchResults.map(r => r.id)).toEqual(['exact', 'starts', 'bare'])
  })

  it('treats a card teaser as text, and a blank one as none', () => {
    const blank = site('blank', 'Beta Hill', { description: '   ' })
    const teaser = site('teaser', 'Beta Hill', { cardDescription: 'A hill above the valley' })
    render(baseOptions([blank, teaser]))
    type('beta')
    expect(latest!.searchResults.map(r => r.id)).toEqual(['teaser', 'blank'])
  })
})

// A query the visitor's own sources cannot answer at all is answered from the
// whole database, and the button says so. The search page passes
// `widenToAllSources`; the globe does not, because there the same flag decides
// which dots the map draws.
describe('useSiteSearch widens to all sources when the visitor\'s sources have no match', () => {
  const API_SITE = {
    id: 'api-1', n: 'Great Zimbabwe National Monument', la: -20.27, lo: 30.93,
    s: 'unesco', t: 'Monument', p: null, d: 'The ruins of Great Zimbabwe',
  }

  function stubApi(sites: unknown[] = [API_SITE]) {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ sites }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    return fetchMock
  }

  const settle = () => act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve() })

  it('searches the whole database and reports it, where the own sources found nothing', async () => {
    const fetchMock = stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }], { widenToAllSources: true }))
    type('great zimbabwe')

    expect(latest!.autoAllSources).toBe(true)
    expect(latest!.allSourcesActive).toBe(true)
    expect(latest!.isSearching).toBe(true)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(String(fetchMock.mock.calls[0][0])).toContain('q=great%20zimbabwe')

    await settle()
    expect(latest!.isSearching).toBe(false)
    expect(latest!.searchResults.map(r => r.id)).toEqual(['api-1'])
  })

  it('leaves the search alone where the visitor\'s own sources do have the match', () => {
    const fetchMock = stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Great Zimbabwe' }], { widenToAllSources: true }))
    type('great zimbabwe')
    expect(latest!.autoAllSources).toBe(false)
    expect(latest!.allSourcesActive).toBe(false)
    expect(latest!.searchResults.map(r => r.id)).toEqual(['curated'])
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('stays off without the option, so the globe keeps the choice to the visitor', () => {
    const fetchMock = stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }]))
    type('great zimbabwe')
    expect(latest!.autoAllSources).toBe(false)
    expect(latest!.allSourcesActive).toBe(false)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('does not widen a query the visitor is still typing', () => {
    const fetchMock = stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }], { widenToAllSources: true }))
    type('gr') // two characters: the results row answers nothing yet either
    expect(latest!.autoAllSources).toBe(false)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('a click on the button stops the widening for that query', async () => {
    stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }], { widenToAllSources: true }))
    type('great zimbabwe')
    expect(latest!.allSourcesActive).toBe(true)

    act(() => latest!.dismissAutoAllSources())
    expect(latest!.autoAllSources).toBe(false)
    expect(latest!.allSourcesActive).toBe(false)
    expect(latest!.searchResults).toEqual([])
    await settle()
    // The answer that was already in flight is not shown as the result of a
    // search the visitor turned off
    expect(latest!.allSourcesActive).toBe(false)
  })

  it('widens again for the next query, and forgets the dismissal', async () => {
    stubApi()
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }], { widenToAllSources: true }))
    type('great zimbabwe')
    act(() => latest!.dismissAutoAllSources())
    type('stonehenge walls')
    expect(latest!.autoAllSources).toBe(true)
    await settle()
  })

  it('does not widen a query the whole database could not answer either', async () => {
    stubApi([])
    render(baseOptions([{ ...TEMPLE, id: 'curated', title: 'Alpha' }], { widenToAllSources: true }))
    type('qqqq zzzz')
    await settle()
    expect(latest!.searchResults).toEqual([])
    expect(latest!.autoAllSources).toBe(true) // the button stays on: it is the wider search
  })
})

