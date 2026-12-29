/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import LibraryPage from '../LibraryPage'

vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/layout/AiNoticeBanner', () => ({ default: () => null }))
vi.mock('../../components/library/LibraryDetailCard', () => ({ default: () => null }))

const first = { period: 'Early', slug: 'early', count: 1 }
const stats = { total_sources: 1, period_count: 1, by_type: { story: 1 } }
const source = { id: 'one', title: 'Source', citation_count: 1, reliability_tier: 2, source_types: ['story'], parent_refs: [] }
const routes = {
  index: '/data/library/index.json',
  stats: '/data/library/stats.json',
  period: '/data/library/periods/early.json',
}
const request = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>()
const visible = new Map<Element, () => void>()
let root: Root

function show(overrides: Record<string, () => Promise<Response>> = {}) {
  request.mockImplementation(async url => {
    const { pathname, searchParams } = new URL(url, location.origin)
    const key = searchParams.get('q') || pathname
    if (key in overrides) return overrides[key]()
    if (pathname === routes.index) return Response.json([first])
    if (pathname === routes.stats) return Response.json(stats)
    if (pathname === routes.period) return Response.json({ ...first, total: 1, sources: [source] })
    return Response.json({ items: [{ ...source, title: searchParams.get('type') || key }], total: 1 })
  })
  return act(async () => root.render(<LibraryPage />))
}

function input(value: string) {
  const field = document.querySelector<HTMLInputElement>('.library-search-input')!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLButtonElement>(selector)!.click())
}

function waitForSearch() {
  return act(async () => { await vi.advanceTimersByTimeAsync(300) })
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', request)
  vi.stubGlobal('IntersectionObserver', class {
    private element?: Element
    constructor(private callback: (entries: { isIntersecting: boolean }[]) => void) {}
    observe(element: Element) {
      this.element = element
      visible.set(element, () => this.callback([{ isIntersecting: true }]))
    }
    disconnect() { if (this.element) visible.delete(this.element) }
  })
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  visible.clear()
  request.mockReset()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('cancels the debounce when clearing a search', async () => {
  await show()
  input('old')
  await click('.library-search-clear')
  await waitForSearch()
  expect(request.mock.calls.filter(([url]) => url.includes('/library/search'))).toHaveLength(0)
  expect(document.querySelector('.library-period-section')).not.toBeNull()
})

it('keeps the active type when a pending search timer would otherwise replace it', async () => {
  await show()
  input('sample')
  await click('.library-filter-chip')
  await waitForSearch()
  expect(document.querySelector('.library-card-title')?.textContent).toBe('story')
})

it('ignores a delayed search response after a newer search succeeds', async () => {
  let finish!: (response: Response) => void
  await show({ old: () => new Promise(resolve => { finish = resolve }) })
  input('old')
  await waitForSearch()
  input('current')
  await waitForSearch()
  await act(async () => finish(Response.json({ items: [{ ...source, title: 'old' }], total: 1 })))
  expect(document.querySelector('.library-card-title')?.textContent).toBe('current')
})

it('reconnects lazy loading to the new sections when returning from search', async () => {
  await show()
  input('sample')
  await waitForSearch()
  await click('.library-search-clear')
  const section = document.querySelector('.library-period-section')!
  await act(async () => visible.get(section)?.())
  expect(section.textContent).toContain(source.title)
})

it('does not retry a failing visible period in an observer loop', async () => {
  await show({ [routes.period]: async () => new Response(null, { status: 503 }) })
  const section = document.querySelector('.library-period-section')!
  await act(async () => visible.get(section)?.())
  expect(visible.has(section)).toBe(false)
  expect(section.textContent).toMatch(/unavailable/i)
})

it('shows HTTP failure instead of claiming the library is empty', async () => {
  await show({ [routes.index]: async () => new Response(null, { status: 503 }) })
  expect(document.body.textContent).toMatch(/unavailable/i)
  expect(document.body.textContent).not.toContain('No library data')
})

it('distinguishes a failed search from a valid count of zero', async () => {
  await show({ missing: async () => new Response(null, { status: 503 }) })
  input('missing')
  await waitForSearch()
  expect(document.body.textContent).toContain('Search unavailable')
  expect(document.body.textContent).not.toContain('0 results')
})
