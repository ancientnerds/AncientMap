// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchSites, getCurrentSites, type SiteData } from '../../data/sites'
import { SourceLoader } from '../../services/SourceLoader'
import SearchPage from '../SearchPage'

vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/LocalBookmarks', () => ({ default: () => null }))
vi.mock('../../components/SitePopupOverlay', () => ({ SitePopupOverlay: ({ site }: { site: SiteData }) => <div role="dialog">{site.title}</div> }))
vi.mock('../../components/FeedbackPrompt', () => ({ default: () => null }))
vi.mock('../../analytics', () => ({ track: vi.fn(), pageType: () => 'search', searchTerm: (q: string) => q }))
vi.mock('../../data/DataStore', async importOriginal => ({
  ...await importOriginal<typeof import('../../data/DataStore')>(),
  DataStore: { getSources: () => [{ id: 'unesco', name: 'UNESCO', recordCount: 1 }] },
}))
vi.mock('../../data/sites', async importOriginal => ({
  ...await importOriginal<typeof import('../../data/sites')>(),
  fetchSites: vi.fn(),
  getCurrentSites: vi.fn(),
  addSourceSites: vi.fn(),
  getDefaultEnabledSourceIds: () => ['ancient_nerds'],
}))

const local: SiteData = {
  id: 'local', title: 'Local site', sourceId: 'ancient_nerds', category: 'Temple',
  location: 'Peru', period: 'Unknown', coordinates: [-70, -12], description: '',
}
const remote = { id: 'remote', n: 'Remote site', s: 'unesco', la: 12, lo: 30, cd: 'A teaser' }
let root: Root
let host: HTMLDivElement
const error = () => host.querySelector('[role=alert]')?.textContent
const loading = () => host.querySelector('.search-loading-wrap')
const click = (selector: string) => act(async () => host.querySelector<HTMLButtonElement>(selector)!.click())
const random = () => click('.search-bar-random-btn')
const allSources = () => click('.news-page-chip')

async function render() {
  await act(async () => root.render(<SearchPage />))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('fetch', vi.fn())
  vi.mocked(fetchSites).mockResolvedValue([local])
  host = document.createElement('div')
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('search page request failures', () => {
  it('keeps excluded countries and categories when another source finishes loading', async () => {
    const original = [local, { ...local, id: 'other', category: 'City', location: 'Greece' }]
    vi.mocked(fetchSites).mockResolvedValueOnce(original)
    vi.mocked(getCurrentSites).mockReturnValueOnce([
      ...original, { ...local, id: 'new', sourceId: 'unesco', location: 'Italy' },
    ])
    vi.spyOn(SourceLoader, 'loadSources').mockImplementation(async (ids, callbacks) => {
      callbacks?.onSourceLoaded?.(ids[0], [])
    })
    await render()
    await click('.search-bar-filter-btn')
    await click('.sf-section:nth-child(2) button')
    await click('button[title=Peru]')
    await click('.sf-section:nth-child(3) button')
    await click('button[title=Temple]')
    await click('.sf-section:last-child button')
    await click('.source-legend-item')
    expect(host.querySelector('button[title=Greece]')?.classList.contains('inactive')).toBe(true)
    expect(host.querySelector('button[title=City]')?.classList.contains('inactive')).toBe(true)
    expect(host.querySelector('button[title=Italy]')?.classList.contains('active')).toBe(true)
  })

  it('applies Category None to all-source responses even with no local source selected', async () => {
    vi.useFakeTimers()
    await render()
    await allSources()
    await click('.search-bar-filter-btn')
    await click('.sf-section:nth-child(3) button')
    await click('.sf-section:nth-child(3) .legend-action-btn:last-child')
    await click('.sf-section:last-child button')
    await click('.sf-section:last-child .legend-action-btn:last-child')
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ sites: [remote] }))
    const input = host.querySelector('input')!
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Remote')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(host.querySelector('[role=status]')?.textContent).toContain('0 sites found')
    expect(host.textContent).not.toContain(remote.n)
  })

  it.each([
    ['HTTP 429', async () => new Response(null, { status: 429 })],
    ['Connection failed', async () => { throw new TypeError('Connection failed') }],
    ['sites', async () => Response.json({ detail: 'maintenance' })],
  ] as const)('ends a failed random draw, reports %s and lets the visitor retry', async (reason, respond) => {
    await render()
    await allSources()
    vi.mocked(fetch).mockImplementationOnce(respond).mockResolvedValueOnce(Response.json({ sites: [remote] }))
    await random()
    expect(loading()).toBeNull()
    expect(error()).toContain(reason)
    await random()
    expect(error()).toBeUndefined()
    expect(host.querySelector('.site-card-desc')?.textContent).toBe(remote.cd)
  })

  it('does not present a previous draw as a failed draw’s result', async () => {
    await render()
    await random()
    expect(host.textContent).toContain(local.title)
    await allSources()
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 503 }))
    await random()
    expect(host.textContent).not.toContain(local.title)
    expect(error()).toContain('HTTP 503')
  })

  it('does not let an older draw replace the latest choice', async () => {
    await render()
    await allSources()
    let finish!: (response: Response) => void
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await random()
    await allSources()
    await random()
    await act(async () => finish(Response.json({ sites: [remote] })))
    expect(host.textContent).toContain(local.title)
    expect(host.textContent).not.toContain(remote.n)
    expect(loading()).toBeNull()
  })

  it('cancels a pending draw when the visitor starts typing', async () => {
    await render()
    await allSources()
    let finish!: (response: Response) => void
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await random()
    const input = host.querySelector('input')!
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'x')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(loading()).toBeNull()
    await act(async () => finish(Response.json({ sites: [remote] })))
    expect(host.textContent).not.toContain(remote.n)
  })

  it('stops the startup spinner when the initial source load rejects', async () => {
    vi.mocked(fetchSites).mockRejectedValueOnce(new Error('Failed to load sites: HTTP 503'))
    await render()
    expect(loading()).toBeNull()
    expect(error()).toContain('HTTP 503')
    expect(host.querySelector('input')?.disabled).toBe(true)
  })

  it('identifies an opt-in source that failed and clears the error when deselected', async () => {
    vi.spyOn(SourceLoader, 'loadSources').mockImplementation(async (ids, callbacks) => {
      callbacks?.onSourceError?.(ids[0], 'HTTP 502')
    })
    await render()
    await click('.search-bar-filter-btn')
    await click('.sf-section:last-child button')
    await click('.source-legend-item')
    expect(error()).toContain('UNESCO')
    expect(error()).toContain('HTTP 502')
    await click('.source-legend-item')
    expect(error()).toBeUndefined()
  })

  it('reports a detail failure for a site absent from the local data', async () => {
    await render()
    await allSources()
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ sites: [remote] }))
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
    await random()
    await click('.site-card-open')
    expect(error()).toContain('HTTP 404')
    expect(host.querySelector('[role=dialog]')).toBeNull()
  })

  it('never opens the cached record when the API confirms a withdrawal', async () => {
    await render()
    await random()
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 410 }))
    await click('.site-card-open')
    expect(host.querySelector('[role=dialog]')).toBeNull()
    expect(error()).toContain('410')
  })

  it('still opens a downloaded site when the device is offline', async () => {
    await render()
    await random()
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await click('.site-card-open')
    expect(host.querySelector('[role=dialog]')?.textContent).toBe(local.title)
  })

  it('cancels a detail request when the visitor clears the results', async () => {
    await render()
    await random()
    let finish!: (response: Response) => void
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await click('.site-card-open')
    await click('.search-bar-clear')
    await act(async () => finish(Response.json({ id: local.id, name: local.title, lat: -12, lon: -70, sourceId: local.sourceId })))
    expect(host.querySelector('[role=dialog]')).toBeNull()
  })
})
