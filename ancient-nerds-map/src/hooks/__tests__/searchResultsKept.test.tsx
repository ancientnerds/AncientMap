/**
 * The matches the visitor already has: they stay when a filter drops most of the API's 50 rows,
 * and the globe's list stays on screen between two keystrokes.
 *
 * @vitest-environment jsdom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SiteData } from '../../data/sites'
import { useSiteSearch, type UseSiteSearchOptions, type UseSiteSearchReturn } from '../useSiteSearch'

vi.mock('../../analytics', () => ({ track: vi.fn(), pageType: () => 'globe', searchTerm: (q: string) => q }))

const temple = (id: string, location: string, description = ''): SiteData => ({
  id, title: `Temple ${id}`, location, description, category: 'Temple', period: 'Unknown', periodStart: null,
  sourceId: 'ancient_nerds', coordinates: [30, 25],
})
const row = (id: string, c: string, d?: string) => ({ id, n: `Temple ${id}`, s: 'other', la: 25, lo: 30, t: 'Temple', c, d })
const OWN = [temple('e1', 'Egypt', 'Described'), temple('e2', 'Egypt'), temple('e3', 'Egypt'), temple('i1', 'Italy')]
/** The API sends its first 50 rows and knows nothing about the visitor's filters. */
const FIRST_50 = [...Array.from({ length: 49 }, (_, i) => row(`italy-${i}`, 'Italy')), row('x1', 'Egypt', 'Described')]

const everything: UseSiteSearchOptions = {
  sites: OWN, sourceNameMap: {}, selectedSources: ['ancient_nerds'],
  selectedCategories: ['Temple'], allCategories: ['Temple'],
  selectedCountries: ['Egypt', 'Italy'], allCountries: ['Egypt', 'Italy'],
  ageRange: [-5000, 1500], searchAllSources: false, applyFiltersToSearch: true, detailsReady: true,
}
const onlyEgypt = { ...everything, selectedCountries: ['Egypt'] }

let root: Root
let search: UseSiteSearchReturn
let respond: (rows: object[]) => Promise<void>
function Harness({ options }: { options: UseSiteSearchOptions }) {
  search = useSiteSearch(options)
  return null
}
const render = (options: UseSiteSearchOptions) => act(() => root.render(<Harness options={options} />))
const edit = (query: string) => act(() => search.setSearchQuery(query))
const wait = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })
const type = (query: string) => { edit(query); wait(200) }
const found = () => search.searchResults.map(site => site.id)

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(resolve => {
    respond = rows => act(async () => resolve(Response.json({ sites: rows })))
  })))
  root = createRoot(document.createElement('div'))
})

afterEach(() => {
  act(() => root.unmount())
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('"All sources" with an active filter', () => {
  it('adds to the matches of the own sources when the filter drops rows of the answer', async () => {
    render(onlyEgypt)
    type('temple')
    expect(found()).toEqual(['e1', 'e2', 'e3'])
    render({ ...onlyEgypt, searchAllSources: true })
    await respond(FIRST_50)
    // Described sites first, as in every other list, and inside each group the API's rows first.
    expect(found()).toEqual(['x1', 'e1', 'e2', 'e3'])
  })

  it('lists a site once when both the answer and the loaded sites have it', async () => {
    render({ ...onlyEgypt, searchAllSources: true })
    type('temple')
    await respond([row('e2', 'Egypt'), row('i1', 'Italy')])
    expect(found().sort()).toEqual(['e1', 'e2', 'e3'])
  })

  it('keeps hits outside the one chosen country out, also from a country without a button', async () => {
    render({ ...onlyEgypt, searchAllSources: true })
    type('temple')
    await respond([row('hvalsey', 'Greenland'), row('x1', 'Egypt', 'Described')])
    expect(found()).toEqual(['x1', 'e1', 'e2', 'e3'])
  })

  it('shows the answer alone when no filter dropped a row', async () => {
    render({ ...everything, searchAllSources: true })
    type('temple')
    await respond(FIRST_50)
    expect(found()).toEqual(FIRST_50.map(({ id }) => id))
  })
})

describe('the globe list between two keystrokes', () => {
  it('keeps the matches of the last term until the next one has settled', () => {
    render(everything)
    type('temple')
    expect(found()).toEqual(['e1', 'e2', 'e3', 'i1'])
    const shown = search.searchResults
    edit('temple i')
    wait(199)
    expect(search.isSearching).toBe(true)
    expect(search.searchResults).toBe(shown)
    wait(1)
    expect(search.isSearching).toBe(false)
    expect(found()).toEqual(['i1'])
  })

  it('empties at once when the field is cleared', () => {
    render(everything)
    type('temple')
    edit('')
    expect(search.isSearching).toBe(false)
    expect(found()).toEqual([])
  })
})
