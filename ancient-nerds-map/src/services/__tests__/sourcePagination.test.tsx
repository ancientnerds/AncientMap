// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import DownloadManager from '../../components/DownloadManager'
import { CACHE_BUSTER } from '../../constants/buildInfo'
import { OfflineStorage } from '../OfflineStorage'
import { SourceLoader } from '../SourceLoader'
import { reportAchievementEvent } from '../../utils/cardApi'

// Exercise real page boundaries with small fixtures. The existing worker and
// globe start tests pin the production request to the actual API limit.
vi.mock('../../data/compactSites', async importOriginal => ({
  ...await importOriginal<typeof import('../../data/compactSites')>(),
  SITE_PAGE_LIMIT: 2,
}))
vi.mock('../GlobeStartCache', () => ({
  globeStartLayerUrls: () => [], missingGlobeStartFiles: async () => [], startFilesSize: () => 0,
}))
vi.mock('../../utils/cardApi', () => ({ reportAchievementEvent: vi.fn() }))

const row = (id: string) => ({ id, s: 'extra', n: id, la: 10, lo: 30, cd: 'Card ' + id })
const page = (ids: string[], dataSource = 'postgres') => Response.json({
  dataSource, sites: ids.map(row), count: ids.length,
})
const urls = () => vi.mocked(fetch).mock.calls.map(([url]) => new URL(String(url), location.origin).search)

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('requestIdleCallback', (callback: () => void) => callback())
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('single-source loading', () => {
  it('loads a short final page after multiple full ones and publishes the converted rows once', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b']))
      .mockResolvedValueOnce(page(['c', 'd'])).mockResolvedValueOnce(page(['e']))
    const onSourceLoaded = vi.fn()
    await SourceLoader.loadSources(['extra'], { onSourceLoaded })
    expect(urls()).toEqual([
      '?source=extra&limit=2&' + CACHE_BUSTER,
      '?source=extra&limit=2&skip=2&' + CACHE_BUSTER,
      '?source=extra&limit=2&skip=4&' + CACHE_BUSTER,
    ])
    expect(onSourceLoaded).toHaveBeenCalledOnce()
    expect(onSourceLoaded.mock.calls[0][1].map((s: { id: string }) => s.id)).toEqual(['a', 'b', 'c', 'd', 'e'])
    expect(onSourceLoaded.mock.calls[0][1][4].cardDescription).toBe('Card e')
    expect(SourceLoader.getStates().get('extra')).toMatchObject({ state: 'loaded', siteCount: 5 })
  })

  it('accepts an empty last page when the count is a multiple of the page size', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b'])).mockResolvedValueOnce(page([]))
    const callbacks = { onSourceLoaded: vi.fn(), onSourceError: vi.fn() }
    await SourceLoader.loadSources(['exact'], callbacks)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(callbacks.onSourceLoaded).toHaveBeenCalledOnce()
    expect(callbacks.onSourceError).not.toHaveBeenCalled()
    expect(SourceLoader.getStates().get('exact')?.siteCount).toBe(2)
  })

  it.each(['snapshot', 'legacy'])('reads the entire %s response once, whatever its size', async origin => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b', 'c'], origin))
    await SourceLoader.loadSources([origin])
    expect(fetch).toHaveBeenCalledOnce()
    expect(SourceLoader.getStates().get(origin)?.siteCount).toBe(3)
  })

  it.each([
    ['repeat', () => page(['a', 'b'])],
    ['overlap', () => page(['b'])],
    ['switched', () => page(['c'], 'snapshot')],
    ['malformed', () => Response.json({ dataSource: 'postgres' })],
    ['failed', () => new Response(null, { status: 503 })],
  ] as const)('reports a page error (%s) without publishing any part of the source', async (sourceId, next) => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b'])).mockResolvedValueOnce(next())
    const callbacks = { onSourceLoaded: vi.fn(), onSourceError: vi.fn() }
    await SourceLoader.loadSources([sourceId], callbacks)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(callbacks.onSourceLoaded).not.toHaveBeenCalled()
    expect(callbacks.onSourceError).toHaveBeenCalledOnce()
    expect(SourceLoader.getStates().get(sourceId)).toMatchObject({ state: 'error', siteCount: 0 })
  })
})

describe('single-source offline download', () => {
  async function download() {
    vi.spyOn(OfflineStorage, 'getDownloadState').mockResolvedValue({
      sources: { ancient_nerds: { cached: true, downloadedAt: '', siteCount: 1 } },
      basemapQuality: 'none', basemapQualities: [], empires: [], lastUpdated: '',
    })
    vi.spyOn(OfflineStorage, 'getStorageEstimate').mockResolvedValue({ used: 0, quota: 100 })
    vi.spyOn(OfflineStorage, 'saveSites').mockResolvedValue()
    const host = document.createElement('div')
    const root = createRoot(host)
    const click = (selector: string) => act(async () => host.querySelector<HTMLElement>(selector)!.click())
    try {
      await act(async () => root.render(<DownloadManager
        isOpen onClose={() => {}} sources={[{ id: 'extra', name: 'Extra', count: 3, color: '#fff' }]}
        isOffline={false} onToggleOffline={() => {}} ensureOfflineWorker={null}
      />))
      await click('.dm-tab:last-child')
      await click('.dm-item')
      await click('.dm-download-btn')
      return host.querySelector('[role=alert]')?.textContent
    } finally {
      act(() => root.unmount())
    }
  }

  it('stores all compact pages together, without a build suffix', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b'])).mockResolvedValueOnce(page(['c']))
    expect(await download()).toBeUndefined()
    expect(urls()).toEqual(['?source=extra&limit=2', '?source=extra&limit=2&skip=2'])
    expect(OfflineStorage.saveSites).toHaveBeenCalledExactlyOnceWith('extra', ['a', 'b', 'c'].map(row))
  })

  it.each([
    ['repeated page', () => page(['a', 'b'])],
    ['changed origin', () => page(['a', 'b', 'c'], 'snapshot')],
    ['failed follow-up', () => new Response(null, { status: 502 })],
  ] as const)('never saves a partial download after a %s', async (_reason, next) => {
    vi.mocked(fetch).mockResolvedValueOnce(page(['a', 'b'])).mockResolvedValueOnce(next())
    expect(await download()).toContain('Extra')
    expect(OfflineStorage.saveSites).not.toHaveBeenCalled()
    expect(reportAchievementEvent).not.toHaveBeenCalled()
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
