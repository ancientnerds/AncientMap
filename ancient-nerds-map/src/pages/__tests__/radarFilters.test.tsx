// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import LyraRadarPage from '../LyraRadarPage'
import type RadarMap from '../../components/RadarMap'

const auth = vi.hoisted(() => ({ founder: false }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth.founder ? { token: 'test-token', user: { is_founder: true } } : { token: null, user: null } }))
vi.mock('../../components/ProposalsReview', () => ({
  default: ({ onNavigateRadar }: { onNavigateRadar: (id: string) => void }) =>
    <button id="review" onClick={() => onNavigateRadar(rows[0].id)}>Review candidate</button>,
}))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/SitePopupOverlay', () => ({ SitePopupOverlay: () => null }))
vi.mock('../../components/RadarMap', () => ({
  default: ({ items, onPinItem, onHoverItem, onViewport, highlightId, scan }: React.ComponentProps<typeof RadarMap>) => (
    <>
      <button id="pins" data-highlight={highlightId} data-scan={scan}
        onMouseEnter={() => onHoverItem(items[0]?.id ?? null)} onMouseLeave={() => onHoverItem(null)}
        onClick={() => items.length && onPinItem(items[items.length - 1].id)}>{items.length}</button>
      <button id="view-north" onClick={() => onViewport(new Set([items[0].id]))}>Pan</button>
    </>
  ),
}))

const rows = Array.from({ length: 48 }, (_, index) => ({
  id: '00000000-0000-0000-0000-' + String(index).padStart(12, '0'),
  display_name: 'Temple ' + index, country: 'Peru', site_type: 'Temple',
  original_name: null, aliases: index === 22 ? ['El Álamo'] : [],
  enrichment_status: 'enriched', enrichment_score: index === 0 ? 0 : null, event_kind: 'new_place', source_count: 2,
  is_speculative: false, location_conflict: false, top_news_category: 'excavation',
  lat: index < 41 ? 20 : null, lon: 12, period_name: 'Iron Age', mention_count: 0,
  first_seen: '2026-10-10T00:00:00Z', updated_at: '2026-10-10T00:00:00Z',
}))

let root: Root
let host: HTMLDivElement
const get = (selector: string) => host.querySelector<HTMLElement>(selector)
const click = async (selector: string) => {
  const button = get(selector)
  expect(button, selector).toBeTruthy()
  await act(async () => button!.click())
}
const detail = (row: typeof rows[number]) => ({
  ...row, description: 'Details of ' + row.display_name, facts: ['Unlinked claim'], evidence: [
    { deep_url: 'https://youtu.be/abcd?t=0', channel_name: 'Channel', video_id: 'abcd',
      timestamp_seconds: 0, published_at: null, facts: ['At the opening'] },
  ],
})
async function mount(items = rows, load = async (id: string) => Response.json(detail(items.find(r => r.id === id)!))) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.endsWith('/radar/index')) return Response.json({ items, revision: 'v1' })
    if (url.includes('/radar/item/')) return load(url.split('/').pop()!)
    return Response.json({ items: [], has_more: false })
  }))
  await act(async () => root.render(<LyraRadarPage />))
}
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} })))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  localStorage.clear()
  history.replaceState(null, '', '/radar.html')
})
afterEach(() => {
  act(() => root.unmount())
  auth.founder = false
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('uses one public index for 48 excavations, 41 mapped, with paginated cards and local alias search', async () => {
  await mount()
  expect(get('#pins')?.textContent).toBe('41')
  expect(get('[role=status]')?.textContent).toContain('48')
  expect(host.querySelectorAll('[data-radar-id]').length).toBeLessThan(48)
  const input = get('input[type=search]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'alamo peru')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(get('#pins')?.textContent).toBe('1')
  expect(get('[data-radar-id]')?.textContent).toContain('Temple 22')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('excludes disputed points, rejected and speculative records, keeps warnings and handles repeated filters', async () => {
  await mount([{ ...rows[0], location_conflict: true }, { ...rows[1], is_speculative: true },
    { ...rows[2], enrichment_status: 'rejected' }, { ...rows[3], event_kind: 'new_evidence' }])
  expect(get('#pins')?.textContent).toBe('1')
  expect(host.textContent).toContain('Location disputed')
  expect(host.textContent).not.toContain('Temple 1')
  expect(host.textContent).not.toContain('Temple 2')
  await click('[data-event=new_evidence]')
  await click('[data-event=new_evidence]')
  expect(get('[data-radar-id]')?.textContent).toContain('Temple 3')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(1)
})

it('opens a map point even with no mentions, preserves second zero and separates unlinked claims', async () => {
  await mount([rows[0]])
  await click('#pins')
  expect(location.hash).toBe('#item=' + rows[0].id)
  expect(get('[data-radar-id] [data-radar-open]')?.getAttribute('aria-pressed')).toBe('true')
  expect(get('[role=dialog]')?.textContent).toContain('At the opening')
  expect(get('[role=dialog]')?.textContent).toContain('Data completeness 0%')
  expect(get('[role=dialog] a')?.textContent).toContain('0:00')
  expect(get('[role=dialog]')?.textContent).toContain('Unverified')
  await click('[aria-label="Close details"]')
  expect(location.hash).toBe('')
})

it('ignores late responses after the visitor selects another site', async () => {
  let finish!: (value: Response) => void
  await mount(rows.slice(0, 2), id => id === rows[0].id
    ? new Promise(resolve => { finish = resolve }) : Promise.resolve(Response.json(detail(rows[1]))))
  await click('[data-radar-id="' + rows[0].id + '"] [data-radar-open]')
  await click('[data-radar-id="' + rows[1].id + '"] [data-radar-open]')
  await act(async () => finish(Response.json(detail(rows[0]))))
  expect(get('[role=dialog]')?.textContent).toContain('Details of Temple 1')
  expect(host.textContent).not.toContain('Details of Temple 0')
})

it('does not request unlisted or private items from a deep link even when storage is blocked', async () => {
  history.replaceState(null, '', '#item=' + rows[0].id)
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied') })
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied') })
  await mount(rows.slice(1))
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(host.textContent).toContain('unavailable')
})

it('starts phones in the list and keeps selection across map and list views', async () => {
  vi.mocked(matchMedia).mockImplementation(query => ({
    matches: query.includes('max-width'), addEventListener() {}, removeEventListener() {},
  } as unknown as MediaQueryList))
  await mount(rows.slice(0, 3))
  expect(get('#pins')).toBeNull()
  await click('[aria-label="Show map"]')
  await click('#pins')
  await click('[aria-label="Show list"]')
  expect(get('[role=dialog]')).toBeNull()
  expect(document.activeElement).toBe(get('[data-radar-id] [data-radar-open][aria-pressed=true]'))
  expect(get('[data-radar-id]:has([data-radar-open][aria-pressed=true])')?.textContent).toContain('Temple 2')
  expect(location.hash).toContain(rows[2].id)
})

it('remembers public filters, distinguishes new evidence and resets all local preferences', async () => {
  await mount(rows.slice(0, 3))
  await click('[data-event=new_place]')
  act(() => root.unmount())
  root = createRoot(host)
  await mount([...rows.slice(0, 3), rows[4]])
  expect(get('[data-event=new_place]')?.getAttribute('aria-pressed')).toBe('true')
  await click('[data-since]')
  expect(get('[data-radar-id]')?.textContent).toContain('Temple 4')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(1)
  await click('[data-reset]')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(4)
})

it('keeps the previous public index on a transient failure and removes a withdrawn detail after refresh', async () => {
  await mount([rows[0]])
  await click('#pins')
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ revision: 'v2' }))
    .mockResolvedValueOnce(new Response('', { status: 503 }))
  await act(async () => { window.dispatchEvent(new Event('online')) })
  expect(get('[data-radar-id]')).toBeTruthy()
  expect(host.textContent).toContain('Retry')
  vi.mocked(fetch).mockResolvedValue(Response.json({ items: [], revision: 'v2' }))
  await click('[data-retry]')
  expect(get('[role=dialog]')).toBeNull()
  expect(get('[data-radar-id]')).toBeNull()
})

it('keeps the founder queue and user contributions out of public storage and URLs', async () => {
  auth.founder = true
  await mount(rows, async () => Response.json({
    ...detail(rows[0]), enrichment_score: null, source: 'user', data_sources: [], videos: [], external_sources: [],
  }))
  await click('#review')
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/radar/item/'), expect.objectContaining({
    headers: { Authorization: 'Bearer test-token' }, cache: 'no-store',
  }))
  expect(host.textContent).toContain('Awaiting review')
  expect(get('.lyra-discovery-percentage')).toBeNull()
  expect(get('.lyra-score-breakdown')).toBeNull()
  expect(get('.rd-unverified')?.textContent).toContain('At the opening')
  expect(location.hash).toBe('')
  expect(localStorage.length).toBe(0)
  auth.founder = false
  await act(async () => root.render(<LyraRadarPage />))
  expect(host.textContent).not.toContain('Awaiting review')
})

it('guards founder decisions with the review version and refreshes conflicts', async () => {
  auth.founder = true
  await mount(rows, async () => Response.json({
    ...detail(rows[0]), review_version: 'version/1', data_sources: [], videos: [], external_sources: [],
  }))
  await click('#review')
  await click('.radar-dismiss-btn')
  vi.mocked(fetch).mockResolvedValueOnce(new Response('', { status: 409 }))
  await click('.radar-dismiss-confirm')
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/dismiss?review_version=version%2F1'), expect.objectContaining({
    method: 'POST', headers: { Authorization: 'Bearer test-token' },
  }))
  expect(get('[role=alert]')?.textContent).toContain('changed')
  expect(get('.radar-dismiss-btn')).toBeNull()
})

it('combines all filters and restores disputed and speculative warnings on request', async () => {
  await mount([rows[0], { ...rows[1], is_speculative: true }, { ...rows[2], period_name: 'Roman' },
    { ...rows[3], top_news_category: 'survey' }, { ...rows[4], enrichment_status: 'promoted' },
    { ...rows[5], source_count: 1 }])
  await click('.rd-search button')
  const values = ['Iron Age', 'excavation', 'enriched', '2']
  const controls = host.querySelectorAll('select')
  await act(async () => controls.forEach((select, index) => {
    select.value = values[index]
    select.dispatchEvent(new Event('change', { bubbles: true }))
  }))
  expect(get('#pins')?.textContent).toBe('1')
  await click('input[type=checkbox]')
  expect(get('#pins')?.textContent).toBe('2')
  expect(get('[data-row="1"]')?.textContent).toContain('Speculative')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('routes new evidence to the exact globe site and only verifies explicit timestamped citations', async () => {
  const id = rows[0].id
  const site = { ...rows[0], event_kind: 'new_evidence', enrichment_status: 'promoted', enrichment_score: null, site_id: id }
  const ref = detail(site).evidence[0]
  history.replaceState(null, '', '#item=' + id + '&evidence=a')
  await mount([site], async () => Response.json({
    ...detail(site), evidence: [
      { ...ref, verified: true, event_id: 'a' },
      { ...ref, verified: true, event_id: 'b', timestamp_seconds: null, facts: ['Undated'] },
      { ...ref, verified: false, event_id: 'c', facts: ['Unsupported'] },
    ],
  }))
  expect(get('[role=dialog]')?.textContent).not.toContain('Data completeness')
  expect(get('.rd-globe-link')?.getAttribute('href')).toBe('/globe.html#focus=' + id)
  expect(get('.rd-reference[aria-current=true]')?.textContent).toContain('At the opening')
  expect(get('.rd-citation-link')?.getAttribute('href')).toBe('#item=' + id + '&evidence=a')
  expect(get('.rd-unverified .rd-citation-link')).toBeNull()
  expect(get('[role=dialog] section')?.textContent).toContain('At the opening')
  expect(get('.rd-unverified')?.textContent).toContain('Undated')
  expect(get('.rd-unverified')?.textContent).toContain('Unsupported')
  expect(get('.rd-unverified')?.textContent).toContain('Unlinked claim')
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(vi.mocked(fetch).mock.calls.every(([, init]) => init?.credentials === 'omit')).toBe(true)
})

it('preserves scroll position and restores the keyboard focus when leaving the map', async () => {
  vi.mocked(matchMedia).mockImplementation(query => ({
    matches: query.includes('max-width'), addEventListener() {}, removeEventListener() {},
  } as unknown as MediaQueryList))
  await mount()
  const list = get('.radar-split-cards')!
  const remembered = get('[data-row="7"] [data-radar-open]')!
  act(() => remembered.focus())
  list.scrollTop = 3200
  await act(async () => list.dispatchEvent(new Event('scroll')))
  await click('[aria-label="Show map"]')
  await click('[aria-label="Show list"]')
  expect(list.scrollTop).toBe(3200)
  expect(document.activeElement).toBe(remembered)
})

const register = { kind: 'register', url: 'https://sites.example/item/7', locator: 'Entry 7', origin_id: 'Catalog 7' }
const paper = { kind: 'scholarly', url: 'https://journal.example/23', locator: 'Page 23', origin_id: 'Article 23' }
const review = '.rd-source-review'
async function reviewCandidate(overrides: object = {}) {
  auth.founder = true
  await mount(rows, async () => Response.json({
    ...detail(rows[0]), source: 'lyra', review_version: 'v/1', location_hold: false, source_review_eligible: true,
    data_sources: [], videos: [], external_sources: [], ...overrides,
  }))
  await click('#review')
}
async function setField(name: string, value: string) {
  const field = get(review + ' [name="' + name + '"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}
async function fillReference(index: number, ref: typeof register) {
  await setField('url' + index, ref.url)
  await setField('locator' + index, ref.locator)
  await setField('origin_id' + index, ref.origin_id)
}

it.each([
  { source: 'user' }, { enrichment_status: 'rejected' }, { enrichment_status: 'promoted' },
  { location_conflict: true }, { location_hold: true }, { source_review_eligible: false },
  { review_version: null }, { site_id: rows[1].id }, { source_review_eligible: undefined }, { is_speculative: true },
])('withholds source review for ineligible records %j', async overrides => {
  await reviewCandidate(overrides)
  expect(get('.lyra-discovery-card')).toBeTruthy()
  expect(get(review + ' form')).toBeNull()
  expect(get(review + ' summary')).toBeNull()
})

it.each([register, paper])('requires explicit founder confirmation before saving one $kind reference', async ref => {
  await reviewCandidate({ reviewed_sources: [register] })
  await click(review + ' summary')
  expect(get(review + ' a')?.getAttribute('href')).toBe(register.url)
  expect(get(review)?.textContent).toContain(register.locator)
  expect(get(review)?.textContent).toContain('automatic review')
  await setField('kind', ref.kind)
  await fillReference(0, ref)
  expect(get(review + ' button[type=submit]')?.hasAttribute('disabled')).toBe(true)
  await click(review + ' input[type=checkbox]')
  await click(review + ' button[type=submit]')
  expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining('/radar/' + rows[0].id + '/sources?review_version=v%2F1'), expect.objectContaining({
    method: 'POST', headers: { Authorization: 'Bearer test-token', 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed: true, sources: [ref] }),
  }))
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(host.textContent).toContain('Sources saved')
  expect(localStorage.length).toBe(0)
})

it('requires distinct publications and links, resets consent on edits and refreshes stale source reviews', async () => {
  await reviewCandidate()
  await click(review + ' summary')
  await setField('kind', 'other')
  await fillReference(0, register)
  await fillReference(1, { ...paper, origin_id: '  CATALOG 7 ' })
  const submit = review + ' button[type=submit]'
  const check = review + ' input[type=checkbox]'
  await click(check)
  expect(get(submit)?.hasAttribute('disabled')).toBe(true)
  await setField('origin_id1', paper.origin_id)
  expect((get(check) as HTMLInputElement).checked).toBe(false)
  await setField('url1', 'http://sites.example/item/7/#second')
  await click(check)
  expect(get(submit)?.hasAttribute('disabled')).toBe(true)
  await setField('url1', 'javascript:void(0)')
  await click(check)
  expect(get(submit)?.hasAttribute('disabled')).toBe(true)
  await setField('url1', paper.url)
  await click(check)
  vi.mocked(fetch).mockResolvedValueOnce(new Response('', { status: 409 }))
  await click(submit)
  expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining('/sources?review_version='), expect.objectContaining({
    body: JSON.stringify({ confirmed: true, sources: [register, paper].map(ref => ({ ...ref, kind: 'other' })) }),
  }))
  expect(get('[role=alert]')?.textContent).toContain('changed')
  expect(get(review)).toBeNull()
})

it('keeps entered sources on a non-conflict validation error', async () => {
  await reviewCandidate()
  await click(review + ' summary')
  await fillReference(0, register)
  await click(review + ' input[type=checkbox]')
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ detail: 'Check the entry' }, { status: 422 }))
  await click(review + ' button[type=submit]')
  expect(get(review + ' [role=alert]')?.textContent).toContain('Check the entry')
  expect((get(review + ' [name=url0]') as HTMLInputElement).value).toBe(register.url)
})

it('shows earlier citations as read-only when a candidate is on hold', async () => {
  await reviewCandidate({ location_hold: true, reviewed_sources: [register, { ...paper, url: 'javascript:alert(1)' }] })
  await click(review + ' summary')
  expect(get(review + ' form')).toBeNull()
  expect(get(review)?.textContent).toContain(paper.origin_id)
  expect(host.querySelectorAll(review + ' a')).toHaveLength(1)
  expect(get(review + ' a')?.getAttribute('href')).toBe(register.url)
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('restores the original split pane, stats, AI notice and responsive card columns', async () => {
  vi.stubGlobal('ResizeObserver', class {
    constructor(private callback: (entries: { contentRect: { width: number } }[]) => void) {}
    observe() { this.callback([{ contentRect: { width: 1000 } }]) }
    disconnect() {}
  })
  await mount()
  expect(get('.lyra-discoveries-filters .radar-filter-toggle')?.getAttribute('aria-expanded')).toBe('false')
  expect(get('.page-stats-bar')?.textContent).toContain('41 mapped')
  expect(get('.radar-split-view .radar-split-map #pins')).toBeTruthy()
  expect(get('.radar-split-cards .ai-notice-banner')).toBeTruthy()
  expect(host.querySelectorAll('.lyra-discoveries-grid > .lyra-discoveries-column')).toHaveLength(3)
  expect(get('.lyra-discovery-card [data-radar-open]')).toBeTruthy()
  expect(get('.radar-globe-toggle')?.textContent).toContain('Hide globe')
  await click('.radar-globe-toggle')
  expect(get('.radar-split-view.globe-collapsed')).toBeTruthy()
  expect(get('#pins')).toBeNull()
  await click('.radar-globe-toggle')
  expect(get('#pins')?.textContent).toBe('41')
})

it('pages locally, keeps the full globe, and reveals a deep link or a pin outside the first page', async () => {
  history.replaceState(null, '', '#item=' + rows[46].id)
  await mount()
  expect(get('[data-row="46"] [data-radar-open]')?.getAttribute('aria-pressed')).toBe('true')
  await click('[aria-label="Close details"]')
  expect(document.activeElement).toBe(get('[data-row="46"] [data-radar-open]'))
  await click('[aria-label="Previous results"]')
  expect(get('[data-row="0"]')).toBeTruthy()
  expect(get('#pins')?.textContent).toBe('41')
  await click('#pins')
  expect(get('[data-row="40"] [data-radar-open]')?.getAttribute('aria-pressed')).toBe('true')
  expect(get('[role=dialog]')?.textContent).toContain('Temple 40')
  expect(fetch).toHaveBeenCalledTimes(3)
})

it('moves the keyboard focus across card pages and back to the first result', async () => {
  await mount()
  const move = async (key: string) => {
    await act(async () => document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true })))
  }
  act(() => get('[data-row="0"] [data-radar-open]')!.focus())
  await move('End')
  expect(document.activeElement).toBe(get('[data-row="47"] [data-radar-open]'))
  await move('Home')
  expect(document.activeElement).toBe(get('[data-row="0"] [data-radar-open]'))
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('synchronizes hover in both directions and keeps viewport filtering opt-in', async () => {
  await mount(rows.slice(0, 3))
  const point = get('#pins')!
  const card = get('[data-row="0"]')!
  await act(async () => point.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
  expect(card.classList.contains('is-hovered')).toBe(true)
  await act(async () => point.dispatchEvent(new MouseEvent('mouseout', { bubbles: true })))
  expect(card.classList.contains('is-hovered')).toBe(false)
  await act(async () => card.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
  expect(point.dataset.highlight).toBe(rows[0].id)
  await click('#view-north')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(3)
  await click('.rd-map-tools button[aria-pressed=false]')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(1)
  expect(point.textContent).toBe('3')
  await click('.radar-globe-toggle')
  await click('.rd-saved .news-page-chip.active')
  expect(host.querySelectorAll('[data-radar-id]')).toHaveLength(3)
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('leaves the sweep off for visitors requesting reduced motion', async () => {
  vi.mocked(matchMedia).mockImplementation(query => ({
    matches: query.includes('reduced-motion'), addEventListener() {}, removeEventListener() {},
  } as unknown as MediaQueryList))
  await mount(rows.slice(0, 3))
  expect(get('#pins')?.dataset.scan).toBe('false')
  expect(get('.rd-map-tools')?.textContent).not.toContain('scan')
})
