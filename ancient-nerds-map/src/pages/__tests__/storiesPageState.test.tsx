/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import NewsFeedPage from '../NewsFeedPage'

vi.mock('../../data/DataStore', () => ({ DataStore: { loadSources: vi.fn(async () => {}) } }))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))

let root: Root
const feed = vi.fn<(url: string) => Promise<Response>>()

function stories(id: number) {
  const item = { id, headline: `Story ${id}`, video: { id: 'v', channel_name: 'Channel' } }
  return Response.json({ items: [item], has_more: false, page: 1, total_count: 1 })
}

beforeEach(async () => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} })
  feed.mockReset().mockImplementation(async () => stories(1))
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.includes('/news/feed')) return feed(url)
    if (url.includes('/news/filters')) return Response.json({
      channels: [{ id: 'c1', name: 'Channel One' }], sites: [], categories: [], periods: [], countries: [],
      news_categories: ['excavation', 'dating'], speculative_tags: ['giants'],
    })
    return new Response(null, { status: 503 })
  })
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<NewsFeedPage />))
  await click('Filters')
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function click(label: string) {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent!.trim().startsWith(label))!
  await act(async () => button.click())
}

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

async function pullToRefresh() {
  await act(async () => {
    document.querySelector('.news-page')!.dispatchEvent(new WheelEvent('wheel', { deltaY: -500 }))
  })
}

const activeChips = () =>
  [...document.querySelectorAll('.news-page-filters-body .news-page-chip.active')].map(b => b.textContent)
const lastRequest = () => new URL(feed.mock.lastCall![0], 'https://example.org').searchParams
const pullText = () => document.querySelector('.news-page-pull-text')!.textContent
const filterCount = () => document.querySelector('.news-page-filters-count')?.textContent

describe('the Topic row', () => {
  // Only speculative stories carry a tag, and 'speculative' itself is no chip:
  // no story ever matches a category chip and a tag chip together.
  it('replaces a news category by a speculative tag', async () => {
    await click('Excavation')
    await click('Giants')
    expect(activeChips()).toEqual(['Giants'])
    expect(filterCount()).toBe('1')
    expect(lastRequest().get('speculative_tag')).toBe('giants')
    expect(lastRequest().has('news_category')).toBe(false)
  })

  it('replaces a speculative tag by a news category', async () => {
    await click('Giants')
    await click('Dating')
    expect(activeChips()).toEqual(['Dating'])
    expect(filterCount()).toBe('1')
    expect(lastRequest().get('news_category')).toBe('dating')
    expect(lastRequest().has('speculative_tag')).toBe(false)
  })

  it('switches a topic off on the second click and leaves other rows alone', async () => {
    await click('Channel One')
    await click('Giants')
    expect(activeChips()).toEqual(['Channel One', 'Giants'])
    await click('Giants')
    expect(activeChips()).toEqual(['Channel One'])
    expect(lastRequest().get('channel_id')).toBe('c1')
    expect(lastRequest().has('speculative_tag')).toBe(false)
  })
})

describe('the Updated indicator', () => {
  it('ends when a filter asks for other stories', async () => {
    await pullToRefresh()
    await wait(600)
    expect(pullText()).toBe('Updated')
    feed.mockReturnValue(new Promise(() => {}))
    await click('Channel One')
    expect(pullText()).toBe('Pull to refresh')
    expect(document.querySelector('.news-page-loading')).not.toBeNull()
  })

  it('does not appear for a refresh that a filter change has replaced', async () => {
    await pullToRefresh()
    await wait(200)
    expect(pullText()).toBe('Refreshing')
    feed.mockReturnValue(new Promise(() => {}))
    await click('Channel One')
    expect(document.querySelector('.news-page-loading')).not.toBeNull()
    await wait(400)
    expect(pullText()).toBe('Pull to refresh')
  })

  it('shows a refresh started after the filter change for its full time', async () => {
    await pullToRefresh()
    await wait(600)
    await click('Channel One')
    await pullToRefresh()
    expect(pullText()).toBe('Refreshing')
    await wait(600)
    expect(pullText()).toBe('Updated')
    await wait(899)
    expect(pullText()).toBe('Updated')
    await wait(1)
    expect(pullText()).toBe('Pull to refresh')
  })

  it('leaves no timer behind when the page closes during a refresh', async () => {
    await pullToRefresh()
    await act(async () => root.unmount())
    await wait(600)
    expect(vi.getTimerCount()).toBe(0)
    root = createRoot(document.body.appendChild(document.createElement('div')))
  })
})
