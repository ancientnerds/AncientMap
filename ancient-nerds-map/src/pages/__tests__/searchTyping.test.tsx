// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SiteData } from '../../data/sites'
import SearchPage from '../SearchPage'

vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/LocalBookmarks', () => ({ default: () => null }))
vi.mock('../../components/SitePopupOverlay', () => ({ SitePopupOverlay: () => null }))
vi.mock('../../components/FeedbackPrompt', () => ({ default: () => null }))
vi.mock('../../analytics', () => ({ track: vi.fn(), pageType: () => 'search', searchTerm: (q: string) => q }))
vi.mock('../../data/DataStore', () => ({ DataStore: { getSources: () => [] } }))
vi.mock('../../data/sites', async importOriginal => ({
  ...await importOriginal<typeof import('../../data/sites')>(),
  fetchSites: async () => sites,
  getDefaultEnabledSourceIds: () => ['ancient_nerds'],
}))

const sites: SiteData[] = Array.from({ length: 125 }, (_, i) => ({
  id: String(i),
  title: i === 45 ? 'Machu Picchu' : `Mac ${i}`,
  sourceId: 'ancient_nerds', category: 'Temple', location: 'Peru', period: 'Unknown',
  coordinates: [0, 0], description: 'An archaeological site.', cardDescription: `Card teaser ${i}`,
}))

let root: Root
let host: HTMLDivElement
let input: HTMLInputElement
function type(q: string, ms = 220) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, q)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  act(() => { vi.advanceTimersByTime(ms) })
}

beforeEach(async () => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
  host = document.createElement('div')
  root = createRoot(host)
  await act(async () => root.render(<SearchPage />))
  input = host.querySelector('input')!
})

afterEach(() => {
  act(() => root.unmount())
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('typing on the search page', () => {
  it('keeps one character idle and previews ma locally before the network debounce', () => {
    type('m')
    expect(host.querySelector('.site-card')).toBeNull()
    type('ma', 75)
    expect(host.querySelector('.site-card')).not.toBeNull()
    expect(host.querySelector('.search-prompt')).toBeNull()
    expect(host.querySelector('[role=status]')?.textContent).toContain('100')
    act(() => { vi.advanceTimersByTime(300) })
    expect(fetch).not.toHaveBeenCalled()
    type('machu picchu')
    expect(host.querySelector('.site-card-open')?.getAttribute('aria-label')).toBe('Open Machu Picchu')
    type('m', 0)
    expect(host.querySelector('.site-card')).toBeNull()
  })

  it('does not force synchronous layout to size each teaser in a broad result grid', () => {
    const measure = vi.spyOn(Element.prototype, 'clientWidth', 'get')
    type('mac')
    expect(host.querySelector('.site-card-desc')?.textContent).toBe('Card teaser 0')
    expect(measure.mock.instances.filter(el => (el as Element).classList.contains('site-card-desc'))).toHaveLength(0)
  })

  it('still waits for three settled letters before widening to all sources', () => {
    type('xy')
    expect(fetch).not.toHaveBeenCalled()
    type('xyz', 100)
    expect(fetch).not.toHaveBeenCalled()
    type('xyzz', 100)
    expect(fetch).not.toHaveBeenCalled()
    act(() => { vi.advanceTimersByTime(100) })
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(vi.mocked(fetch).mock.calls[0][0]).toContain('q=xyzz')
  })

  it('does not widen a local match when backspacing past an empty preview', () => {
    type('mac')
    type('maczzzz', 75)
    expect(host.querySelector('.site-card')).toBeNull()
    type('mac', 0)
    expect(fetch).not.toHaveBeenCalled()
    act(() => { vi.advanceTimersByTime(250) })
    expect(fetch).not.toHaveBeenCalled()
    expect(host.querySelector('.site-card')).not.toBeNull()
  })

  it('ignores a late failure after a newer all-sources answer', async () => {
    let fail!: (reason: Error) => void
    vi.mocked(fetch)
      .mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
      .mockResolvedValueOnce(Response.json({
        sites: [{ id: 'outside', n: 'New answer', la: 0, lo: 0, s: 'other' }],
      }))
    type('zzzz')
    await act(async () => { type('yyyy') })
    const first = () => host.querySelector('.site-card-open')?.getAttribute('aria-label')
    expect(first()).toBe('Open New answer')
    await act(async () => fail(new Error('late error')))
    expect(first()).toBe('Open New answer')
  })
})
