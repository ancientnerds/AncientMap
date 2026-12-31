/** @vitest-environment jsdom */
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { categorizePeriod } from '../../data/sites'
import DbAuditPage from '../DbAuditPage'

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { is_founder: true }, token: 'test' }),
}))
vi.mock('../../components/layout/PageHeader', () => ({
  default: ({ children, rightSection }: { children: ReactNode; rightSection: ReactNode }) => <>{children}{rightSection}</>,
}))
vi.mock('../../components/SitePopupOverlay', () => ({
  SitePopupOverlay: ({ site }: { site: { period: string } }) => <output>{site.period}</output>,
}))
vi.mock('../../components/SiteCard', () => ({ viewOnGlobe: vi.fn() }))

let root: Root
const site = { id: 'one', n: 'Original', s: 'ancient_nerds', la: 12.345678, lo: 0, c: 'Egypt', ea: '2026-01-01' }
const snapshot = {
  id: 'check', snapshot_id: 'check', description: 'Snapshot', created_at: '2026-01-01',
  created_by: 'tester', row_count: 1, site_names: ['Original'], snapshot_type: 'manual', source_id: null,
  changed_count: 0, unchanged_count: 0, deleted_count: 1,
  sites: [{ site_id: 'one', name: 'Original', status: 'deleted', fields: [] }],
}
const count = { pg_count: 6, qdrant_count: 0, delta: null }
const chunks = { ...count, note: 'Chunks' }
const collections = { sites: count, news: count, empires: count, transcripts: chunks, articles: chunks, research: chunks, film_facts: count }
const vectorStatus = { qdrant_available: false, reindex: { running: false }, collections }
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>()

function get<T extends HTMLElement = HTMLElement>(selector: string) {
  const element = document.querySelector<T>(selector)
  expect(element, selector).not.toBeNull()
  return element!
}

async function click(selector: string) {
  await act(async () => get(selector).click())
}

function change(input: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, value: string) {
  const prototype = Object.getPrototypeOf(input)
  Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(input, value)
  input.dispatchEvent(new Event(input instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
}

async function showPage(overrides: Record<string, () => Promise<Response>> = {}) {
  const responses: Record<string, unknown> = {
    '/sites/all': { sites: [site] },
    '/sites/snapshots': { snapshots: [snapshot] },
    '/sites/snapshots/check/preview': snapshot,
    '/sites/one/history': { history: [] },
    '/snapshots/': { snapshots: [{ date: '2026-01-01', sites: 1 }] },
    '/snapshots/pins': { pins: {} },
    '/wiki-images/hero-status': {},
    '/vector-sync/status': vectorStatus,
  }
  fetchMock.mockImplementation(async url => {
    const path = new URL(url, location.origin).pathname.replace(/^\/api/, '')
    if (path in overrides) return overrides[path]()
    if (!(path in responses)) throw new Error('Unexpected request ' + path)
    return Response.json(responses[path])
  })
  await act(async () => root.render(<DbAuditPage />))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('alert', vi.fn())
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  vi.useRealTimers()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  fetchMock.mockReset()
})

it('keeps source counts but never reports zero vectors or missing chunks during a Qdrant outage', async () => {
  await showPage()
  await click('.db-qdrant-pill')
  const rows = document.querySelectorAll('.db-qdrant-row')
  expect(rows).toHaveLength(Object.keys(collections).length)
  for (const row of rows) {
    expect(row.textContent).toContain('6')
    expect(row.textContent).toContain('Unavailable')
    expect(row.querySelector('.db-qdrant-delta')).toBeNull()
  }
})

it('does not report OK when one collection has missing and another has extra points', async () => {
  const equal = { ...count, qdrant_count: 6, delta: 0 }
  const indexed = { ...chunks, qdrant_count: 20 }
  await showPage({
    '/vector-sync/status': async () => Response.json({
      ...vectorStatus, qdrant_available: true, collections: {
        sites: { ...equal, qdrant_count: 5, delta: 1 }, news: { ...equal, qdrant_count: 7, delta: -1 },
        empires: equal, transcripts: indexed, articles: indexed, research: indexed, film_facts: equal,
      },
    }),
  })
  expect(get('.db-qdrant-pill').textContent).not.toContain('OK')
  expect(get('.db-qdrant-pill').classList.contains('db-qdrant-stale')).toBe(true)
})

it('shows which collection is short when only the film facts are', async () => {
  const equal = { pg_count: 6, qdrant_count: 6, delta: 0 }
  await showPage({
    '/vector-sync/status': async () => Response.json({
      ...vectorStatus, qdrant_available: true, collections: {
        sites: equal, news: equal, empires: equal, transcripts: equal, articles: equal, research: equal,
        film_facts: { pg_count: 96, qdrant_count: 0, delta: 96 },
      },
    }),
  })
  expect(get('.db-qdrant-pill').textContent).toContain('-96')
  await click('.db-qdrant-pill')
  const short = [...document.querySelectorAll('.db-qdrant-row')].filter(row => row.querySelector('.stale'))
  expect(short.map(row => row.querySelector('.db-qdrant-col-name')!.textContent)).toEqual(['Film Facts'])
})

it('opens the popup of a site without a stored label with the period its row shows', async () => {
  await showPage({ '/sites/all': async () => Response.json({ sites: [{ ...site, p: -300 }] }) })
  await click('.db-name-link')
  expect(get('output').textContent).toBe(categorizePeriod(-300))
})

it('distinguishes an unreadable hero inventory from sites known to have no hero', async () => {
  await showPage({ '/wiki-images/hero-status': async () => new Response(null, { status: 503 }) })
  expect(get('.db-td-hero').querySelector('[title="No hero image"]')).toBeNull()
  expect(get('.db-td-hero').textContent).toContain('—')
})

it.each([
  ['.db-td-timestamp', '/sites/one/history'],
  ['.db-snapshot-card .db-btn-restore', '/sites/snapshots/check/preview'],
])('sends the founder credentials on %s', async (selector, path) => {
  await showPage()
  await click(selector)
  const request = fetchMock.mock.calls.find(([url]) => url.includes(path))
  expect(new Headers(request?.[1]?.headers).get('Authorization')).toBe('Bearer test')
})

it('allows recovery of deleted rows and warns that a full restore removes later additions', async () => {
  await showPage()
  await click('.db-snapshot-card .db-btn-restore')
  const button = get<HTMLButtonElement>('.db-modal .db-btn-restore')
  expect(button.disabled).toBe(false)
  expect(button.textContent).toMatch(/1 site/)
  expect(get('.db-upload-snapshot-notice').textContent).toMatch(/delete.*added/i)
})

it('does not promise a new checkpoint when undoing a restore', async () => {
  await showPage({
    '/sites/snapshots/check/preview': async () => Response.json({ ...snapshot, snapshot_type: 'undo' }),
  })
  await click('.db-snapshot-card .db-btn-restore')
  expect(get('.db-upload-snapshot-notice').textContent).toMatch(/no new undo checkpoint/i)
})

it('lists removals even when the manual restore only deletes sites', async () => {
  const preview = {
    ...snapshot, deleted_count: 0, unchanged_count: 1,
    sites: [{ ...snapshot.sites[0], status: 'unchanged' }],
    remove_sites: [{ site_id: 'two', name: 'Later addition' }],
  }
  await showPage({
    '/sites/snapshots': async () => Response.json({ snapshots: [preview] }),
    '/sites/snapshots/check/preview': async () => Response.json(preview),
  })
  await click('.db-snapshot-card .db-btn-restore')
  const button = get<HTMLButtonElement>('.db-modal .db-btn-restore')
  expect(button.disabled).toBe(false)
  expect(button.textContent).toMatch(/delete 1 site/i)
  expect(get('.db-snapshot-type').textContent).toBe('MANUAL')
  expect(get('.db-upload-diff').textContent).toContain('DELETELater addition')
  expect(get('.db-upload-snapshot-notice').textContent).not.toContain('not listed')
})

it('warns that undo keeps a recreated site', async () => {
  await showPage()
  await click('.db-snapshot-card .db-btn-restore')
  expect(get('.db-upload-snapshot-notice').textContent).toMatch(/undo.*recreated sites/i)
})

it('discloses discarded pending edits before restoring a snapshot', async () => {
  await showPage()
  await click('.db-td-country')
  const field = get<HTMLInputElement>('.db-inline-input')
  act(() => change(field, 'Italy'))
  act(() => field.blur())
  await click('.db-snapshot-card .db-btn-restore')
  expect(get('.db-upload-snapshot-notice').textContent).toMatch(/discard.*1 pending edit/i)
})

it('reports the server explanation when snapshot integrity checks reject a preview', async () => {
  await showPage({
    '/sites/snapshots/check/preview': async () => Response.json({ detail: 'Incomplete snapshot' }, { status: 409 }),
  })
  await click('.db-snapshot-card .db-btn-restore')
  expect(alert).toHaveBeenCalledWith('Incomplete snapshot')
  expect(document.querySelector('.db-modal .db-btn-restore')).toBeNull()
})

it('rejects a preview pointing to a different checkpoint before restore', async () => {
  await showPage({
    '/sites/snapshots/check/preview': async () => Response.json({ ...snapshot, snapshot_id: 'other' }),
  })
  await click('.db-snapshot-card .db-btn-restore')
  expect(document.querySelector('.db-modal .db-btn-restore')).toBeNull()
  expect(alert).toHaveBeenCalledWith(expect.stringMatching(/preview/i))
})

it('does not silently reuse the original coordinates if an editor clears the field', async () => {
  await showPage()
  await click('.db-edit-btn')
  expect(get<HTMLButtonElement>('.db-modal .db-btn-save').disabled).toBe(false)
  await click('.site-form-coord-clear')
  expect(get<HTMLButtonElement>('.db-modal .db-btn-save').disabled).toBe(true)
})

it('does not round a stored coordinate by focusing and leaving the coordinate field', async () => {
  await showPage()
  await click('.db-edit-btn')
  const input = get<HTMLInputElement>('[aria-label="Coordinates"]')
  act(() => { input.focus(); input.blur() })
  await click('.db-modal .db-btn-save')
  expect(document.querySelector('.db-pending-bar')).toBeNull()
})

it('keeps every pending change and the original value across inline and modal edits', async () => {
  await showPage({ '/sites/batch-update': async () => Response.json({ updated: 1, snapshot_id: 'check' }) })
  for (const country of ['Italy', 'Greece']) {
    await click('.db-td-country')
    const field = get<HTMLInputElement>('.db-inline-input')
    act(() => change(field, country))
    act(() => field.blur())
  }
  await click('.db-edit-btn')
  act(() => change(get<HTMLInputElement>('.site-form input'), 'Renamed'))
  await click('.db-modal .db-btn-save')
  await click('.db-pending-bar .db-btn-commit')
  const review = get('.db-review-list')
  expect(review.textContent).toContain('Egypt')
  expect(review.textContent).toContain('Greece')
  expect(review.textContent).toContain('Renamed')
  await click('.db-modal .db-btn-commit')
  expect(submittedEdit()).toEqual({ id: site.id, changes: { title: 'Renamed', country: 'Greece' } })
})

it('does not let a late snapshot overwrite the selected live version', async () => {
  let finish!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { finish = resolve })
  await showPage({ '/snapshots/2026-01-01.json': () => pending })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  await click('.db-version-card[title^="Snapshot from"]')
  await click('.db-version-card:first-child')
  await act(async () => finish(Response.json({ sites: [{ ...site, n: 'Outdated' }] })))
  expect(get('.db-name-link').textContent).toBe('Original')
})

it('keeps the active source history when the previous source responds late', async () => {
  let finish!: (response: Response) => void
  let first = true
  await showPage({
    '/sites/snapshots': async () => {
      if (!first) return Response.json({ snapshots: [snapshot] })
      first = false
      return new Promise(resolve => { finish = resolve })
    },
  })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  await act(async () => finish(Response.json({ snapshots: [{ ...snapshot, description: 'Wrong source' }] })))
  expect(get('.db-snapshot-desc').textContent).toBe(snapshot.description)
})

it('does not claim the public API is live PostgreSQL while the selected source is pinned', async () => {
  await showPage({ '/snapshots/pins': async () => Response.json({
    pins: { [site.s]: { snapshot_date: '2026-01-01' } },
  }) })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  expect(get('.db-version-card:first-child').textContent).toContain('2026-01-01')
  expect(get('.db-version-card:first-child').textContent).not.toContain('LIVE')
})

it('distinguishes unavailable version information from no snapshots and no pins', async () => {
  const unavailable = async () => new Response(null, { status: 503 })
  await showPage({ '/snapshots/': unavailable, '/snapshots/pins': unavailable, '/sites/snapshots': unavailable })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  expect(get('.db-version-panel-count').textContent).toMatch(/unavailable/i)
  expect(get('.db-version-card:first-child').textContent).toMatch(/unavailable/i)
  expect(document.body.textContent).toMatch(/undo history unavailable/i)
})

it('does not retain an old Qdrant count after a failed poll', async () => {
  vi.useFakeTimers()
  let live = true
  await showPage({
    '/vector-sync/status': async () => live ? Response.json(vectorStatus) : new Response(null, { status: 503 }),
  })
  await click('.db-qdrant-pill')
  expect(document.querySelectorAll('.db-qdrant-row')).toHaveLength(Object.keys(collections).length)
  live = false
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
  expect(document.querySelectorAll('.db-qdrant-row')).toHaveLength(0)
})

it('does not report zero sites created when the snapshot response lacks its result', async () => {
  await showPage({ '/sites/snapshots/create': async () => Response.json({}) })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  await click('.db-version-card-create')
  expect(document.querySelector('.db-toast')).toBeNull()
  expect(alert).toHaveBeenCalledWith(expect.stringMatching(/snapshot/i))
})

it('does not submit a second restore while the first request is pending', async () => {
  await showPage({
    '/sites/snapshots/check/preview': async () => Response.json({ ...snapshot, changed_count: 1 }),
    '/sites/snapshots/check/restore': () => new Promise<Response>(() => {}),
  })
  await click('.db-snapshot-card .db-btn-restore')
  await click('.db-modal .db-btn-restore')
  await click('.db-modal .db-btn-restore')
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/restore'))).toHaveLength(1)
})

it('drops an inline change when the editor puts the original value back', async () => {
  await showPage()
  for (const country of ['Italy', site.c]) {
    await click('.db-td-country')
    const field = get<HTMLInputElement>('.db-inline-input')
    act(() => change(field, country))
    act(() => field.blur())
  }
  expect(document.querySelector('.db-pending-bar')).toBeNull()
})

function submittedEdit() {
  const writes = fetchMock.mock.calls.filter(([url, init]) => url.endsWith('/sites/batch-update') && init?.method === 'POST')
  expect(writes).toHaveLength(1)
  const updates = JSON.parse(String(writes[0][1]?.body))
  expect(updates).toHaveLength(1)
  return updates[0]
}

it.each(['pinned', 'historical'])('does not resubmit unrelated %s values on a title-only edit', async version => {
  const archived = {
    ...site, n: 'Archived title', c: 'Egypt', d: 'Archived description', u: 'https://example.org/archived',
    t: 'Temple', pn: 'Bronze Age',
  }
  const pinned = version === 'pinned'
  await showPage({
    '/sites/all': async () => Response.json({ sites: [pinned ? archived : site] }),
    '/snapshots/pins': async () => Response.json({ pins: pinned ? { [site.s]: { snapshot_date: '2026-01-01' } } : {} }),
    '/snapshots/2026-01-01.json': async () => Response.json({ sites: [archived] }),
    '/sites/batch-update': async () => Response.json({ updated: 1, snapshot_id: 'check' }),
  })
  await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
  if (!pinned) await click('.db-version-card[title^="Snapshot from"]')
  expect(get('.db-name-link').textContent).toBe(archived.n)
  await click('.db-edit-btn')
  act(() => change(get<HTMLInputElement>('.site-form input'), 'Renamed'))
  await click('.db-modal .db-btn-save')
  await click('.db-pending-bar .db-btn-commit')
  expect(Array.from(document.querySelectorAll('.db-review-field'), field => field.textContent)).toEqual(['Name:'])
  await click('.db-modal .db-btn-commit')
  expect(submittedEdit()).toEqual({ id: site.id, changes: { title: 'Renamed' } })
})

it('distinguishes clearing the country in the form from leaving it untouched', async () => {
  await showPage({ '/sites/batch-update': async () => Response.json({ updated: 1, snapshot_id: 'check' }) })
  await click('.db-edit-btn')
  act(() => change(get<HTMLInputElement>('.site-form-row input'), ''))
  await click('.db-modal .db-btn-save')
  await click('.db-pending-bar .db-btn-commit')
  expect(get('.db-review-field').textContent).toBe('Country:')
  expect(get('.db-review-new').textContent).toBe('(empty)')
  await click('.db-modal .db-btn-commit')
  expect(submittedEdit()).toEqual({ id: site.id, changes: { country: null } })
})

it('sends reviewed fields only, preserving coordinate order and explicit clears', async () => {
  await showPage({
    '/sites/all': async () => Response.json({ sites: [{ ...site, d: 'Old text', u: 'https://example.org/old' }] }),
    '/sites/batch-update': async () => Response.json({ updated: 1, snapshot_id: 'check' }),
  })
  await click('.db-edit-btn')
  const [type, period] = document.querySelectorAll<HTMLSelectElement>('.site-form-select')
  const category = Array.from(type.options).find(option => option.value)!.value
  const label = Array.from(period.options).find(option => option.value && option.value !== 'Unknown')!.value
  act(() => {
    change(type, category)
    change(period, label)
    change(get<HTMLInputElement>('[aria-label="Coordinates"]'), '0, -23.456789')
    change(get<HTMLTextAreaElement>('.site-form-textarea'), '')
    change(get<HTMLInputElement>('.site-form input[placeholder="https://..."]'), '')
  })
  await click('.db-modal .db-btn-save')
  await click('.db-pending-bar .db-btn-commit')
  expect(Array.from(document.querySelectorAll('.db-review-field'), field => field.textContent))
    .toEqual(['Type:', 'Period:', 'Description:', 'Coords:', 'Source URL:'])
  expect(get('.db-review-list').textContent).toContain('0, -23.456789')
  await click('.db-modal .db-btn-commit')
  expect(submittedEdit()).toEqual({
    id: site.id,
    changes: { category, period: label, coordinates: [-23.456789, 0], description: null, sourceUrl: null },
  })
})

async function commitCountry() {
  await click('.db-td-country')
  const field = get<HTMLInputElement>('.db-inline-input')
  act(() => change(field, 'Italy'))
  act(() => field.blur())
  await click('.db-pending-bar .db-btn-commit')
  await click('.db-modal .db-btn-commit')
}

it('shows the server editor after commit instead of inventing an audit user', async () => {
  let committed = false
  await showPage({
    '/sites/all': async () => Response.json({ sites: [committed ? { ...site, c: 'Italy', eb: 'editor' } : site] }),
    '/sites/batch-update': async () => {
      committed = true
      return Response.json({ updated: 1, snapshot_id: 'check' })
    },
  })
  await commitCountry()
  expect(submittedEdit()).toEqual({ id: site.id, changes: { country: 'Italy' } })
  expect(get('.db-td-edited').textContent).toBe('editor')
})

it('keeps the review open when an older server rejects the patch without retrying a complete row', async () => {
  await showPage({
    '/sites/batch-update': async () => Response.json({ detail: [{ msg: 'Full row required' }] }, { status: 422 }),
  })
  await commitCountry()
  expect(submittedEdit()).toEqual({ id: site.id, changes: { country: 'Italy' } })
  expect(alert).toHaveBeenCalledWith('Full row required')
  expect(get('.db-review-list').textContent).toContain('Italy')
  expect(document.querySelector('.db-toast')).toBeNull()
})

it('preserves pending edits when the server does not confirm the entire batch', async () => {
  await showPage({ '/sites/batch-update': async () => Response.json({ updated: 0 }) })
  await commitCountry()
  expect(document.querySelector('.db-review-list')).not.toBeNull()
  expect(document.querySelector('.db-toast')).toBeNull()
  expect(alert).toHaveBeenCalledOnce()
})

describe('reloading the rows after a confirmed commit', () => {
  const country = () => get('.db-td-country').textContent
  let reload: () => Promise<Response>
  const commit = async () => {
    let committed = false
    await showPage({
      '/sites/all': async () => committed ? reload() : Response.json({ sites: [site] }),
      '/snapshots/2026-01-01.json': async () => new Response(null, { status: 503 }),
      '/sites/batch-update': async () => {
        committed = true
        return Response.json({ updated: 1, snapshot_id: 'check' })
      },
    })
    await commitCountry()
  }

  it('shows the committed value until the reload answers, then the row of the server', async () => {
    let finish!: (response: Response) => void
    reload = () => new Promise(resolve => { finish = resolve })
    await commit()
    expect(get('.db-toast').textContent).toContain('Committed 1 edits')
    expect(document.querySelector('.db-pending-bar')).toBeNull()
    expect(country()).toContain('Italy')
    await act(async () => finish(Response.json({ sites: [{ ...site, c: 'Greece', eb: 'editor' }] })))
    expect(country()).toContain('Greece')
    expect(get('.db-td-edited').textContent).toBe('editor')
  })

  it('keeps the table and the committed value when the reload fails, and says so', async () => {
    reload = async () => new Response(null, { status: 503 })
    await commit()
    expect(document.querySelector('.db-error')).toBeNull()
    expect(country()).toContain('Italy')
    expect(get('.db-toast').textContent).toContain('Committed 1 edits')
    expect(alert).toHaveBeenCalledOnce()
    expect(alert).toHaveBeenCalledWith(expect.stringMatching(/reload.*HTTP 503/i))
  })

  it('does not present the rows of one version as another one that failed to load', async () => {
    reload = async () => new Response(null, { status: 503 })
    await commit()
    await act(async () => change(get<HTMLSelectElement>('.db-source-badge select'), site.s))
    await click('.db-version-card[title^="Snapshot from"]')
    expect(get('.db-error').textContent).toBe('HTTP 503')
    expect(document.querySelector('.db-name-link')).toBeNull()
  })
})
