/**
 * The table can show a pinned or an older version, while every write goes to the live row.
 * An unchanged value on screen may therefore be older than the live one.
 *
 * @vitest-environment jsdom
 */
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DbAuditPage from '../DbAuditPage'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: { is_founder: true }, token: 'test' }) }))
vi.mock('../../components/layout/PageHeader', () => ({
  default: ({ children, rightSection }: { children: ReactNode; rightSection: ReactNode }) => <>{children}{rightSection}</>,
}))
vi.mock('../../components/SitePopupOverlay', () => ({ SitePopupOverlay: () => null }))
vi.mock('../../components/SiteCard', () => ({ viewOnGlobe: vi.fn() }))
vi.mock('../../components/SiteForm', () => ({ default: () => null }))
vi.mock('../../utils/staticRebuild', () => ({ rebuildStaticData: vi.fn(async () => 'ok') }))

const SNAPSHOT = '2026-01-01'
const citation = { n: 1, title: 'Museum', url: 'https://example.org/m', domain: 'example.org' }
/** What the snapshot files hold: a cut description and rounded coordinates. */
const archived = {
  id: 'one', n: 'Hill', s: 'ancient_nerds', la: 12.34568, lo: 2, t: 'Temple', p: -312, pn: '500 BC - 1 AD',
  c: 'Egypt', d: 'Cut description', u: 'https://example.org/old', i: '/old.jpg', cd: 'Old card', cf: 0.8,
  hu: 'https://example.org/old-hero.jpg', ha: 'https://example.org/credit', dc: [citation],
}
const live = { ...archived, la: 12.345678, d: 'The complete live description', u: 'https://example.org/new', ea: '2026-02-01' }
/** The same row as a file a reviewer edits. */
const exported = {
  id: 'one', name: 'Hill', lat: 12.34568, lon: 2, site_type: 'Temple', period_start: -312, period_name: '500 BC - 1 AD',
  country: 'Egypt', description: 'Cut description', source_url: 'https://example.org/old', thumbnail_url: '/old.jpg',
  card_description: 'Old card', confidence_score: 0.8, hero_url: 'https://example.org/old-hero.jpg',
  hero_attribution_url: 'https://example.org/credit', description_citations: [citation],
}

let root: Root
let current: object[]
/** null: the pin request fails. */
let pins: Record<string, { snapshot_date: string }> | null
/** A held answer of /sites/all. */
let sitesAnswer: Promise<Response> | null
let uploads: Record<string, unknown>[]
let readFile: (text: string) => void

const get = <T extends HTMLElement>(selector: string) => document.querySelector<T>(selector)!
const click = (selector: string) => act(async () => get(selector).click())

async function showPage(rows: object[]) {
  current = rows
  await act(async () => root.render(<DbAuditPage />))
}

async function showSnapshot() {
  const source = get<HTMLSelectElement>('.db-source-badge select')
  await act(async () => {
    source.value = archived.s
    source.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await click('.db-version-card[title^="Snapshot from"]')
}

async function choose(...rows: object[]) {
  await click('.db-upload-btn')
  const input = get<HTMLInputElement>('#upload-file-input')
  Object.defineProperty(input, 'files', { value: [new File([], 'sites.json')] })
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  await act(async () => readFile(JSON.stringify(rows)))
}

/** The rows as the server reads them: null and absent both keep the live value. */
async function apply() {
  await click('.db-modal-upload .db-btn-commit')
  return uploads.map(row => Object.fromEntries(Object.entries(row).filter(([, value]) => value !== null)))
}

beforeEach(() => {
  uploads = []
  pins = {}
  sitesAnswer = null
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('alert', vi.fn())
  vi.stubGlobal('FileReader', class {
    result = ''
    onload?: () => void
    abort() {}
    readAsText() { readFile = text => { this.result = text; this.onload?.() } }
  })
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url, location.origin).pathname.replace(/^\/api/, '')
    if (path === '/sites/all') return sitesAnswer ?? Response.json({ sites: current })
    if (path === `/snapshots/${SNAPSHOT}.json`) return Response.json({ sites: [archived] })
    if (path === '/snapshots/pins') return pins ? Response.json({ pins }) : new Response(null, { status: 503 })
    if (path === '/snapshots/') return Response.json({ snapshots: [{ date: SNAPSHOT, sites: 1 }] })
    if (path === '/sites/snapshots/create') return Response.json({ snapshot_id: 'check', row_count: 1 })
    if (path === '/sites/batch-upload') {
      const { sites } = JSON.parse(String(init?.body))
      uploads.push(...sites)
      const updated = sites.filter((site: { existing_id?: string }) => site.existing_id).length
      return Response.json({ inserted: sites.length - updated, updated, errors: [] })
    }
    return Response.json({ pins: {}, snapshots: [] })
  }))
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('uploading an edited file', () => {
  it('sends only the reviewed change from an older version on screen', async () => {
    await showPage([live])
    await showSnapshot()
    await choose({ ...exported, country: 'Sudan' })
    expect(get('.db-upload-diff').textContent).toContain('Egypt→Sudan')
    expect(await apply()).toEqual([{ existing_id: 'one', country: 'Sudan' }])
  })

  it('sends only the reviewed change from a pinned version', async () => {
    await showPage([archived])
    await choose({ ...exported, card_description: 'New card' })
    expect(await apply()).toEqual([{ existing_id: 'one', card_description: 'New card' }])
  })

  it('matches a row without an ID by name and leaves the rest of the site alone', async () => {
    await showPage([live])
    await choose({ name: 'hill', country: 'Egypt', description: 'Rewritten' })
    expect(await apply()).toEqual([{ existing_id: 'one', name: 'hill', description: 'Rewritten' }])
  })

  it.each([
    ['both coordinates', { lat: 13 }, { lat: 13, lon: 2 }],
    ['the exact year of a new period', { period_name: '1 - 500 AD', period_start: -312 },
      { period_name: '1 - 500 AD', period_start: -312 }],
    ['the period of a new year', { period_start: -20 }, { period_name: '500 BC - 1 AD', period_start: -20 }],
    ['the credit of a new hero image', { hero_url: 'https://example.org/new-hero.jpg' },
      { hero_url: 'https://example.org/new-hero.jpg', hero_attribution_url: exported.hero_attribution_url }],
    ['the hero image of a new credit', { hero_attribution_url: 'https://example.org/new-credit' },
      { hero_url: exported.hero_url, hero_attribution_url: 'https://example.org/new-credit' }],
    ['the sources a new description refers to', { description: 'A temple.[1]' },
      { description: 'A temple.[1]', description_citations: [citation] }],
  ])('sends %s', async (_what, edit, sent) => {
    await showPage([archived])
    await choose({ ...exported, ...edit })
    expect(await apply()).toEqual([{ existing_id: 'one', ...sent }])
  })

  it('does not resend the description with edited sources', async () => {
    const description_citations = [{ ...citation, title: 'National Museum' }]
    await showPage([archived])
    await choose({ ...exported, description_citations })
    expect(await apply()).toEqual([{ existing_id: 'one', description_citations }])
  })

  it('sends every field of a new site', async () => {
    const { id: _id, ...site } = { ...exported, name: 'New temple', reference_links: [{ url: 'https://example.org/a' }] }
    await showPage([live])
    await choose(site)
    expect(await apply()).toEqual([site])
  })
})

describe('a row without an ID that the version on screen does not know', () => {
  const later = { name: 'Found later', lat: 1, lon: 2 }

  it('is refused under an older version, which cannot show whether the site exists', async () => {
    await showPage([live, { ...live, id: 'two', n: 'Found later' }])
    await showSnapshot()
    await choose(later, { ...exported, country: 'Sudan' })
    expect(get('.db-diff-error').textContent).toContain('Found later')
    expect(get('.db-diff-error').textContent).toContain(SNAPSHOT)
    expect(await apply()).toEqual([{ existing_id: 'one', country: 'Sudan' }])
  })

  it('is a new site under the current version', async () => {
    await showPage([live])
    await choose(later)
    expect(await apply()).toEqual([later])
  })

  it('is refused while the public version is pinned: /sites/all then answers from that snapshot', async () => {
    pins = { ancient_nerds: { snapshot_date: SNAPSHOT } }
    await showPage([archived])
    await choose(later, { ...exported, country: 'Sudan' })
    expect(get('.db-diff-error').textContent).toContain('Found later')
    expect(get('.db-diff-error').textContent).toContain(SNAPSHOT)
    expect(await apply()).toEqual([{ existing_id: 'one', country: 'Sudan' }])
  })

  it('is a new site while only another source is pinned', async () => {
    pins = { lyra: { snapshot_date: SNAPSHOT } }
    await showPage([live])
    await choose(later)
    expect(await apply()).toEqual([later])
  })

  it('is refused while the pin status is unavailable', async () => {
    pins = null
    await showPage([live])
    await choose(later)
    expect(get('.db-diff-error').textContent).toMatch(/pin status/i)
    expect(get<HTMLButtonElement>('.db-modal-upload .db-btn-commit').disabled).toBe(true)
  })

  it('is not inserted twice while the table still lacks the first upload', async () => {
    await showPage([live])
    await choose(later)
    let answer!: (response: Response) => void
    sitesAnswer = new Promise(resolve => { answer = resolve })
    expect(await apply()).toEqual([later])
    await choose(later)
    expect(get('.db-diff-error').textContent).toMatch(/reloading/i)
    expect(get<HTMLButtonElement>('.db-modal-upload .db-btn-commit').disabled).toBe(true)
    // Without the new rows the table must not stay in use.
    await act(async () => answer(new Response(null, { status: 503 })))
    expect(get('.db-error').textContent).toBe('HTTP 503')
  })

  it('is refused until the current version has replaced the older one on screen', async () => {
    const twin = { ...live, id: 'two', n: 'Found later' }
    await showPage([live, twin])
    await showSnapshot()
    let answer!: (response: Response) => void
    sitesAnswer = new Promise(resolve => { answer = resolve })
    await click('.db-version-card:first-child')
    await choose(later)
    expect(get('.db-diff-error').textContent).toContain(SNAPSHOT)
    await click('.db-modal-upload .db-btn-cancel')
    await act(async () => answer(Response.json({ sites: [live, twin] })))
    await choose({ ...later, country: 'Sudan' })
    expect(await apply()).toEqual([expect.objectContaining({ existing_id: 'two', country: 'Sudan' })])
  })
})

describe('the periodic refresh', () => {
  const REFRESH_MS = 30_000
  const refresh = (rows: object[]) => act(async () => {
    current = rows
    await vi.advanceTimersByTimeAsync(REFRESH_MS)
  })

  it('shows a change that leaves the edit time and the number of sites alone', async () => {
    vi.useFakeTimers()
    const { cd: _cd, ...withoutCard } = live
    await showPage([withoutCard])
    const missing = () => [...document.querySelectorAll('.db-stat-card')]
      .find(card => card.textContent?.includes('No Card Desc'))?.querySelector('.db-stat-value')?.textContent
    expect(missing()).toBe('1')
    await refresh([live])
    expect(missing()).toBe('0')
  })

  it('keeps the opened part of the table when nothing changed', async () => {
    vi.useFakeTimers()
    const rows = Array.from({ length: 501 }, (_, i) => ({ ...live, id: `site-${i}`, n: `Site ${i}` }))
    await showPage(rows)
    await click('.db-load-more button')
    const shown = document.querySelectorAll('.db-name-link').length
    expect(shown).toBe(501)
    await refresh(structuredClone(rows))
    expect(document.querySelectorAll('.db-name-link')).toHaveLength(shown)
  })
})

describe('a file without changes', () => {
  const result = () => get('.db-diff-empty').textContent

  it('matches the current database when that is on screen', async () => {
    await showPage([archived])
    await choose(exported)
    expect(result()).toContain('all uploaded sites match the current database')
  })

  it('matches the version on screen when that is an older one', async () => {
    await showPage([live])
    await showSnapshot()
    await choose(exported)
    expect(result()).toContain('all uploaded sites match the version on screen')
  })

  it('matches the version on screen when the public one is pinned', async () => {
    // /sites/all answers a pinned source from its snapshot file.
    pins = { ancient_nerds: { snapshot_date: SNAPSHOT } }
    await showPage([archived])
    await choose(exported)
    expect(result()).toContain('all uploaded sites match the version on screen')
  })
})

describe('a name that exists in another source', () => {
  const community = { ...live, id: 'two', s: 'ancient_nerds_community' }
  const toCommunity = async () => {
    await click('.db-upload-btn')
    const target = [...document.querySelectorAll<HTMLElement>('.db-upload-target-pills button')]
      .find(pill => pill.title.includes('Community'))!
    await act(async () => target.click())
  }

  it('updates the site of the target alone', async () => {
    await showPage([live, community])
    await toCommunity()
    await choose({ name: 'Hill', country: 'Sudan' })
    expect(await apply()).toEqual([{ existing_id: 'two', country: 'Sudan' }])
  })

  it('is a new site of the target when only the other source has it', async () => {
    const site = { name: 'Hill', lat: 1, lon: 2 }
    await showPage([live])
    await toCommunity()
    await choose(site)
    expect(get('.nv-new .db-upload-nv-count').textContent).toBe('1')
    expect(await apply()).toEqual([site])
  })

  it('still updates the site whose ID the file names', async () => {
    await showPage([live])
    await toCommunity()
    await choose({ id: 'one', name: 'Hill', country: 'Sudan' })
    expect(await apply()).toEqual([{ existing_id: 'one', country: 'Sudan' }])
  })
})
