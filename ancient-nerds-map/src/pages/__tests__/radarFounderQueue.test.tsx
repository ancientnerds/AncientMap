// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import LyraRadarPage from '../LyraRadarPage'
import type { SiteData } from '../../data/sites'

const founder = vi.hoisted(() => ({ token: 'test-token', user: { is_founder: true } }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => founder }))
vi.mock('../../components/ProposalsReview', () => ({
  default: ({ onNavigateRadar, radarVersion }: { onNavigateRadar: (id: string) => void; radarVersion: number }) => <>
    <input id="open-case" data-version={radarVersion} />
    <button id="review-first" onClick={() => onNavigateRadar(first)}>First</button>
    <button id="review-second" onClick={() => onNavigateRadar(second)}>Second</button>
  </>,
}))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/SitePopupOverlay', () => ({
  SitePopupOverlay: ({ site }: { site: SiteData }) => <output data-id={site.id} data-source={site.sourceId} />,
}))
vi.mock('../../components/RadarMap', () => ({ default: () => null }))

const PAGE_SIZE = 50
const first = '00000000-0000-0000-0000-000000000001'
const second = '00000000-0000-0000-0000-000000000002'
const published = '11111111-1111-1111-1111-111111111111'

const candidate = (overrides: object = {}) => ({
  id: first, display_name: 'Temple', original_name: null, source: 'lyra', enrichment_status: 'enriched',
  enrichment_score: 60, country: 'Peru', site_type: 'Temple', period_name: 'Iron Age', period_start: null,
  period_end: null, lat: 20, lon: 12, mention_count: 1, top_news_category: null, is_speculative: false,
  location_conflict: false, location_hold: false, source_review_eligible: true, review_version: 'v1',
  thumbnail_url: '/data/temple.jpg', site_id: null, reviewed_sources: [], evidence: [], facts: [],
  external_sources: [], unique_videos: 1, unique_channels: 1, last_mentioned: null, nearby_an_site: null,
  rejection_reason: null, commons_url: null, ai_reasoning: null, description: null, ...overrides,
})
type Candidate = ReturnType<typeof candidate>
const answer = (items: Candidate[], page = 1, total = items.length) => Response.json({
  items, total_count: total, page, page_size: PAGE_SIZE, has_more: page * PAGE_SIZE < total,
})

let root: Root
let host: HTMLDivElement
const get = <T extends HTMLElement = HTMLElement>(selector: string) => host.querySelector<T>(selector)
const click = async (selector: string) => {
  const button = get(selector)
  expect(button, selector).toBeTruthy()
  await act(async () => button!.click())
}
async function mount(view: string, respond: (url: URL, init?: RequestInit) => Response | Promise<Response>) {
  history.replaceState(null, '', '/radar.html#' + view)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => respond(new URL(url, 'http://radar.test'), init)))
  await act(async () => root.render(<LyraRadarPage />))
}
const requested = (method = 'GET') => vi.mocked(fetch).mock.calls
  .filter(([, init]) => (init?.method ?? 'GET') === method).map(([url]) => new URL(String(url), 'http://radar.test'))

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  history.replaceState(null, '', '/')
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

// Site details, Lyra, sharing and the editor all address unified_sites by this ID.
it.each([
  { source: 'lyra', enrichment_status: 'promoted', site_id: published, id: published, shown: 'lyra' },
  { source: 'user', enrichment_status: 'promoted', site_id: published, id: published, shown: 'ancient_nerds_community' },
  { source: 'lyra', enrichment_status: 'enriched', site_id: null, id: first, shown: 'lyra' },
  { source: 'user', enrichment_status: 'enriched', site_id: null, id: first, shown: 'ancient_nerds_community' },
])('opens the $enrichment_status $source entry under $id as $shown', async ({ id, shown, ...entry }) => {
  await mount('radar', () => answer([candidate(entry as object)]))
  await click('[aria-label="Site details for Temple"]')
  expect(get('output')?.dataset).toMatchObject({ id, source: shown })
})

// The API counts with a window function, so a page past the end can report 0 or the real total.
it.each([0, PAGE_SIZE])('returns to the last filled page when its only entry is rejected and the API counts %i', async emptyTotal => {
  const full = Array.from({ length: PAGE_SIZE }, (_, i) => candidate({ id: 'full-' + i, display_name: 'Full ' + i }))
  let rejected = false
  await mount('radar', (url, init) => {
    if (init?.method === 'POST') { rejected = true; return Response.json({ success: true }) }
    if (url.searchParams.get('page') === '1') return answer(full, 1, rejected ? PAGE_SIZE : PAGE_SIZE + 1)
    return rejected ? answer([], 2, emptyTotal) : answer([candidate()], 2, PAGE_SIZE + 1)
  })
  await click('.rd-pagination button:last-child')
  expect(get('.rd-pagination')?.textContent).toContain('Page 2 · 51 results')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  expect(get('.rd-pagination')?.textContent).toContain('Page 1 · 50 results')
  expect(host.querySelectorAll('.lyra-discovery-card')).toHaveLength(PAGE_SIZE)
  expect(requested().map(url => url.searchParams.get('page'))).toEqual(['1', '2', '2', '1'])
})

it('steps back over every page that others emptied meanwhile', async () => {
  let cleared = false
  await mount('radar', (url, init) => {
    if (init?.method === 'POST') { cleared = true; return Response.json({ success: true }) }
    const page = Number(url.searchParams.get('page'))
    return cleared && page > 1 ? answer([], page, 1) : answer([candidate({ id: 'page-' + page })], page, cleared ? 1 : 101)
  })
  await click('.rd-pagination button:last-child')
  await click('.rd-pagination button:last-child')
  expect(get('.rd-pagination')?.textContent).toContain('Page 3 · 101 results')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  expect(get('.rd-pagination')?.textContent).toContain('Page 1 · 1 results')
  expect(host.querySelectorAll('.lyra-discovery-card')).toHaveLength(1)
})

it('keeps an empty first page as the honest answer', async () => {
  await mount('radar', () => answer([]))
  expect(get('.rd-pagination')?.textContent).toContain('Page 1 · 0 results')
  expect(fetch).toHaveBeenCalledTimes(1)
})

const typed = [
  { kind: 'other', url: 'https://sites.example/item/7', locator: 'Entry 7', origin_id: 'Catalog 7' },
  { kind: 'other', url: 'https://journal.example/23', locator: 'Page 23', origin_id: 'Article 23' },
]
const form = '.rd-source-review form '
async function setField(name: string, value: string) {
  const field = get(form + '[name="' + name + '"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}
async function submitSources() {
  await setField('kind', 'other')
  for (const [i, { url, locator, origin_id }] of typed.entries()) {
    await setField('url' + i, url)
    await setField('locator' + i, locator)
    await setField('origin_id' + i, origin_id)
  }
  await click(form + 'input[type=checkbox]')
  await click(form + 'button[type=submit]')
}
const entered = () => [...host.querySelectorAll<HTMLInputElement>(form + 'input:not([type=checkbox])')].map(input => input.value)
const typedValues = typed.flatMap(({ url, locator, origin_id }) => [url, locator, origin_id])
const blank = ['', '', '']

/** The first source review meets a newer version of the candidate, the following ones succeed. */
function conflictOnce() {
  let version = 'v1'
  let attempts = 0
  return (url: URL, init?: RequestInit) => {
    if (init?.method === 'POST') {
      if (attempts++) return Response.json({ success: true })
      version = 'v2'
      return Response.json({ detail: 'The reviewed version changed. Reload this case.' }, { status: 409 })
    }
    if (url.pathname.endsWith('/radar/list')) return answer([candidate({ review_version: version })])
    return Response.json(candidate({ id: url.pathname.split('/').pop(), review_version: version }))
  }
}

it('restores the submitted sources in the history after a version conflict and saves them against the new version', async () => {
  await mount('radar', conflictOnce())
  await click('.rd-source-review summary')
  await submitSources()
  expect(get('[role=alert]')?.textContent).toContain('The reviewed version changed')
  expect(entered()).toEqual(typedValues)
  expect(get<HTMLDetailsElement>('.rd-source-review')?.open).toBe(true)
  expect(get<HTMLSelectElement>(form + '[name=kind]')?.value).toBe('other')
  expect(get('[role=alert]')?.textContent).toContain('Your entered sources are kept')
  // The attestation belonged to the earlier version.
  expect(get<HTMLInputElement>(form + 'input[type=checkbox]')?.checked).toBe(false)
  await click(form + 'input[type=checkbox]')
  await click(form + 'button[type=submit]')
  expect(requested('POST').map(url => url.searchParams.get('review_version'))).toEqual(['v1', 'v2'])
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('review_version=v2'), expect.objectContaining({
    body: JSON.stringify({ confirmed: true, sources: typed }),
  }))
  expect(entered()).toEqual(blank)
  expect(get<HTMLDetailsElement>('.rd-source-review')?.open).toBe(false)
})

it('restores the submitted sources only for their own candidate when the review is reopened', async () => {
  await mount('proposals', conflictOnce())
  await click('#review-first')
  await click('.rd-source-review summary')
  await submitSources()
  expect(get('[role=dialog]')).toBeNull()
  await click('#review-second')
  expect(entered()).toEqual(blank)
  await click('.rd-close')
  await click('#review-first')
  expect(entered()).toEqual(typedValues)
})

it('restores refused sources after the review was closed', async () => {
  await mount('proposals', (_url, init) => init?.method === 'POST'
    ? Response.json({ detail: 'Check the entry' }, { status: 422 }) : Response.json(candidate()))
  await click('#review-first')
  await click('.rd-source-review summary')
  await submitSources()
  expect(get(form + '[role=alert]')?.textContent).toContain('Check the entry')
  await click('.rd-close')
  await click('#review-first')
  expect(entered()).toEqual(typedValues)
})

/** The answer to the decision on `first` waits until the test releases it. All other requests are answered at once. */
function slowFirstDecision() {
  let decided = false
  let release!: () => void
  const released = new Promise<void>(resolve => { release = resolve })
  const text = { description: 'A temple above the river with two courts and a well.' }
  const other = candidate({ ...text, id: second, display_name: 'Tomb' })
  return {
    respond: async (url: URL, init?: RequestInit) => {
      if (init?.method === 'POST') {
        if (url.pathname.includes(first)) { await released; decided = true }
        return Response.json({ success: true })
      }
      if (url.pathname.endsWith('/radar/list')) return answer(decided ? [other] : [other, candidate(text)])
      return Response.json(url.pathname.endsWith(second) ? other : candidate(text))
    },
    finish: () => act(async () => release()),
  }
}
const nth = async (selector: string, n: number) => {
  await act(async () => host.querySelectorAll<HTMLElement>(selector)[n].click())
}
const inModal = '.radar-modal input'
async function rename(value: string) {
  const field = get<HTMLInputElement>(inModal)!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

it('leaves the open candidate alone when the answer for the previous one arrives late', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('proposals', respond)
  await click('#review-first')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  await click('.rd-close')
  await click('#review-second')
  await setField('url0', typed[0].url)
  await finish()
  expect(get('[role=dialog]')?.textContent).toContain('Tomb')
  expect(get<HTMLInputElement>(form + '[name=url0]')?.value).toBe(typed[0].url)
  expect(requested().filter(url => url.pathname.endsWith(second))).toHaveLength(1)
})

it('tells the review queue about a late decision without closing its open case', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('proposals', respond)
  await click('#review-first')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  await click('.rd-close')
  const opened = get<HTMLInputElement>('#open-case')!
  opened.value = 'typed into the open case'
  const before = opened.dataset.version
  await finish()
  expect(get<HTMLInputElement>('#open-case')?.value).toBe('typed into the open case')
  expect(get('#open-case')?.dataset.version).not.toBe(before)
})

it('closes the candidate whose own decision was confirmed', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('proposals', respond)
  await click('#review-first')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  expect(get('[role=dialog]')).not.toBeNull()
  await finish()
  expect(get('[role=dialog]')).toBeNull()
})

it('keeps sources typed on one card when a decision on another one reloads the list', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('radar', respond)
  await setField('kind', 'other')
  await setField('url0', typed[0].url)
  await setField('origin_id1', typed[1].origin_id)
  await nth('.radar-dismiss-btn', 1)
  await click('.radar-dismiss-confirm')
  await finish()
  expect(host.querySelectorAll('.lyra-discovery-card')).toHaveLength(1)
  expect(get<HTMLSelectElement>(form + '[name=kind]')?.value).toBe('other')
  expect(entered()).toEqual([typed[0].url, '', '', '', '', typed[1].origin_id])
  expect(get<HTMLDetailsElement>('.rd-source-review')?.open).toBe(true)
})

it('keeps the approval form of one card open when a decision on another one reloads the list', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('radar', respond)
  await nth('.radar-dismiss-btn', 1)
  await click('.radar-dismiss-confirm')
  await nth('.lyra-promote-btn:not([type=submit])', 0)
  await rename('Rock tomb')
  await finish()
  expect(host.querySelectorAll('.lyra-discovery-card')).toHaveLength(1)
  expect(get<HTMLInputElement>(inModal)?.value).toBe('Rock tomb')
  await click('.radar-modal-confirm')
  expect(get(inModal)).toBeNull()
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/radar/' + second + '/promote?review_version=v1'),
    expect.objectContaining({ body: JSON.stringify({ name: 'Rock tomb' }) }))
})

it('keeps the approval form open when the approval of the previous card is confirmed late', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('radar', respond)
  await nth('.lyra-promote-btn:not([type=submit])', 1)
  await click('.radar-modal-confirm')
  await click('.radar-modal-cancel')
  await nth('.lyra-promote-btn:not([type=submit])', 0)
  await rename('Rock tomb')
  await finish()
  expect(get<HTMLInputElement>(inModal)?.value).toBe('Rock tomb')
})

it('closes the approval form of the candidate whose rejection is confirmed', async () => {
  const { respond, finish } = slowFirstDecision()
  await mount('proposals', respond)
  await click('#review-first')
  await click('.radar-dismiss-btn')
  await click('.radar-dismiss-confirm')
  await click('.lyra-promote-btn:not([type=submit])')
  expect(get(inModal)).not.toBeNull()
  await finish()
  expect(get('[role=dialog]')).toBeNull()
  expect(get(inModal)).toBeNull()
})
