/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import NewsFeedPage from '../../../pages/NewsFeedPage'
import NewsFeedPanel from '../../NewsFeedPanel'
import LyraProfileModal from '../../LyraProfileModal'
import { DataStore } from '../../../data/DataStore'
import { useNewsData } from '../useNewsData'

vi.mock('../../../data/DataStore', () => ({ DataStore: { loadSources: vi.fn(async () => {}) } }))
vi.mock('../../layout/PageHeader', () => ({ default: () => null }))

let root: Root
let nextPage: () => void
const feed = vi.fn()
const site = vi.fn()

function page(id: number, hasMore = false) {
  const item = {
    id, headline: 'Story ' + id, site_id: 'p', site_name: 'Petra',
    video: { id: 'v', channel_name: 'Channel' },
    web_sources: [{ title: 'Unsupported URL', url: 'ftp://example.org' }],
  }
  return Response.json({ items: [item], has_more: hasMore, page: hasMore ? 1 : id, total_count: 2 })
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('IntersectionObserver', class {
    constructor(fn: (entries: { isIntersecting: boolean }[]) => void) {
      nextPage = () => fn([{ isIntersecting: true }])
    }
    observe() {}
    disconnect() {}
  })
  feed.mockReset().mockResolvedValueOnce(page(1, true))
  site.mockReset()
  vi.stubGlobal('fetch', async (url: string, opts?: RequestInit) => {
    if (url.includes('/news/feed')) return feed(url, opts)
    if (url.includes('/sites/')) return site()
    if (url.includes('/news/filters')) return Response.json({
      channels: [], categories: [], periods: [], news_categories: [], countries: [],
      sites: Array.from({ length: 11 }, (_, i) => ({ id: 'id' + i, name: 'Site ' + i })),
    })
    return new Response(null, { status: 503 })
  })
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLElement>(selector)!.click())
}

function pullToRefresh() {
  document.querySelector('.news-page')!.dispatchEvent(new WheelEvent('wheel', { deltaY: -500 }))
}

it('does not append a previous filter’s next page to the new results', async () => {
  let finish!: (r: Response) => void
  feed.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve })).mockResolvedValueOnce(page(3))
  await act(async () => root.render(<NewsFeedPage />))
  await act(async () => nextPage())
  await click('.news-page-filters-toggle')
  await click('.news-page-filters-body button.news-page-chip')
  expect(document.body.textContent).toContain('Story 3')
  await act(async () => finish(page(2)))
  expect(document.body.textContent).not.toContain('Story 2')
})

it('ignores a queued callback from a disconnected scroll observer', async () => {
  feed.mockResolvedValueOnce(page(3)).mockResolvedValueOnce(page(2))
  await act(async () => root.render(<NewsFeedPage />))
  const stale = nextPage
  await click('.news-page-filters-toggle')
  await click('.news-page-filters-body button.news-page-chip')
  await act(async () => stale())
  expect(document.body.textContent).not.toContain('Story 2')
})

it('keeps headlines usable when the browser blocks preferences', async () => {
  vi.stubGlobal('localStorage', { getItem() { throw new Error('Storage unavailable') } })
  await act(async () => root.render(<NewsFeedPanel onClose={vi.fn()} />))
  await click('[aria-label="Toggle headlines only"]')
  expect(document.querySelector('[aria-label="Toggle headlines only"]')?.classList.contains('active')).toBe(true)
})

it('does not claim Updated on a failed pull-to-refresh, and allows the next pull', async () => {
  feed.mockResolvedValueOnce(new Response(null, { status: 503 })).mockResolvedValueOnce(page(3))
  await act(async () => root.render(<NewsFeedPage />))
  await act(async () => pullToRefresh())
  await act(async () => { await vi.advanceTimersByTimeAsync(610) })
  expect(document.querySelector('.news-page-error')?.textContent).toContain('503')
  expect(document.querySelector('.news-page-pull-text')?.textContent).not.toBe('Updated')
  await act(async () => pullToRefresh())
  expect(document.body.textContent).toContain('Story 3')
})

it('lets readers filter sites by the displayed name', async () => {
  await act(async () => root.render(<NewsFeedPage />))
  await click('.news-page-filters-toggle')
  const search = document.querySelector<HTMLInputElement>('.news-filter-search')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(search, 'site 10')
    search.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(document.querySelector('.news-page-filters-body')?.textContent).toContain('Site 10')
})

it('treats a response missing the filter lists as unavailable', async () => {
  const original = globalThis.fetch
  vi.stubGlobal('fetch', (url: string, opts?: RequestInit) =>
    url.includes('/news/filters') ? Promise.resolve(Response.json({})) : original(url, opts))
  await act(async () => root.render(<NewsFeedPage />))
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/filter/i)
})

it('keeps malformed channel responses out of the profile', async () => {
  vi.stubGlobal('fetch', async () => Response.json({}))
  await act(async () => root.render(<LyraProfileModal onClose={vi.fn()} />))
  expect(document.body.textContent).toMatch(/channels unavailable/i)
})

it.each(['panel', 'page'])('shows a failed site lookup and allows retry on the %s', async mode => {
  site.mockResolvedValueOnce(new Response(null, { status: 503 }))
  await act(async () => root.render(mode === 'page' ? <NewsFeedPage /> : <NewsFeedPanel onClose={vi.fn()} />))
  await click('.news-page-card-site-name')
  expect(document.querySelector('.news-feed-item [role=alert]')).not.toBeNull()
  expect(document.querySelector<HTMLButtonElement>('.news-page-card-site-name')!.disabled).toBe(false)
})

it('applies the story source protocol rule to expanded cards', async () => {
  await act(async () => root.render(<NewsFeedPanel onClose={vi.fn()} />))
  await click('.news-feed-item')
  expect(document.querySelector('a[href^="ftp:"]')).toBeNull()
})

it('distinguishes an unavailable heartbeat from a reported offline pipeline', async () => {
  await act(async () => root.render(<NewsFeedPanel onClose={vi.fn()} />))
  expect(document.querySelector('.news-feed-live-text')?.textContent).toBe('UNKNOWN')
})

it.each(['panel', 'page'])('keeps stories readable when source names are unavailable on the %s', async mode => {
  const unavailable = Promise.reject(new Error('Source registry unavailable'))
  // Keep the baseline from raising an unhandled rejection in the test runner.
  void unavailable.catch(() => {})
  vi.mocked(DataStore.loadSources).mockReturnValueOnce(unavailable)
  await act(async () => root.render(mode === 'page' ? <NewsFeedPage /> : <NewsFeedPanel onClose={vi.fn()} />))
  expect(document.body.textContent).toContain('Story 1')
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/source/i)
})

it('leaves unavailable profile totals visibly missing', async () => {
  await act(async () => root.render(<LyraProfileModal onClose={vi.fn()} />))
  const totals = [...document.querySelectorAll('.lyra-poster-status-val')].map(e => e.textContent)
  expect(totals).toEqual(Array(6).fill('—'))
  expect(document.querySelector('.lyra-poster-led')?.getAttribute('title')).toMatch(/unavailable/i)
})

it.each(['panel', 'page'])('retries the page that failed and keeps the loaded stories on the %s', async mode => {
  feed.mockResolvedValueOnce(new Response(null, { status: 503 })).mockResolvedValueOnce(page(2))
  await act(async () => root.render(mode === 'page' ? <NewsFeedPage /> : <NewsFeedPanel onClose={vi.fn()} />))
  if (mode === 'page') await act(async () => nextPage())
  else await click('.news-feed-load-more')
  await click('.news-page-error button, .news-feed-error button')
  expect(feed.mock.calls.map(([url]) => new URL(url, 'https://example.org').searchParams.get('page'))).toEqual(['1', '2', '2'])
  expect(document.body.textContent).toContain('Story 1')
  expect(document.body.textContent).toContain('Story 2')
})

it('retries a failed refresh from the first page', async () => {
  feed.mockResolvedValueOnce(page(2)).mockResolvedValueOnce(new Response(null, { status: 503 })).mockResolvedValueOnce(page(3))
  await act(async () => root.render(<NewsFeedPage />))
  await act(async () => nextPage())
  await act(async () => pullToRefresh())
  await click('.news-page-error button')
  expect(document.body.textContent).toContain('Story 3')
  expect(document.body.textContent).not.toContain('Story 2')
})

it('keeps the loaded totals in the ticker when only their refresh fails', async () => {
  const original = globalThis.fetch
  const totals = (count: number) => Response.json({
    total_items: count, total_videos: 1, total_articles: 0, total_channels: 1,
    total_duration_hours: 1, latest_item_date: null,
  })
  const stats = vi.fn().mockResolvedValueOnce(totals(41))
    .mockResolvedValueOnce(new Response(null, { status: 502 })).mockResolvedValueOnce(totals(43))
  vi.stubGlobal('fetch', (url: string, opts?: RequestInit) =>
    url.includes('/news/stats') ? stats() : original(url, opts))
  feed.mockResolvedValueOnce(page(2)).mockResolvedValueOnce(page(3))
  const refresh = async () => {
    await act(async () => pullToRefresh())
    await act(async () => { await vi.advanceTimersByTimeAsync(2_000) })
  }
  const ticker = () => document.querySelector('.news-ticker')?.textContent

  await act(async () => root.render(<NewsFeedPage />))
  expect(ticker()).toContain('41 stories')
  await refresh()
  expect(stats).toHaveBeenCalledTimes(2)
  expect(document.body.textContent).toContain('Story 2')
  expect(ticker()).toContain('41 stories')
  await refresh()
  expect(ticker()).toContain('43 stories')
})

it('reports a failed reload beside the earlier data, and never shows it for another path', async () => {
  const answers = vi.fn().mockResolvedValueOnce(Response.json('first'))
    .mockResolvedValueOnce(new Response(null, { status: 502 }))
  vi.stubGlobal('fetch', answers)
  let current!: ReturnType<typeof useNewsData<string>>
  const Probe = ({ path }: { path: string }) => {
    current = useNewsData<string>(path)
    return null
  }
  await act(async () => root.render(<Probe path="/a" />))
  expect(current).toMatchObject({ state: 'ready', data: 'first' })
  await act(async () => current.reload())
  expect(current).toMatchObject({ state: 'failed', data: 'first' })

  let finish!: (r: Response) => void
  answers.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
  await act(async () => root.render(<Probe path="/b" />))
  expect(current).toMatchObject({ state: 'loading', data: null })
  await act(async () => finish(new Response(null, { status: 502 })))
  expect(current).toMatchObject({ state: 'failed', data: null })
})
