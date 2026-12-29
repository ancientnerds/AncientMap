// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { OfflineStorage } from '../../services/OfflineStorage'
import { BasemapCache } from '../../services/BasemapCache'
import { EmpireCache } from '../../services/EmpireCache'
import { VectorLayerCache } from '../../services/VectorLayerCache'
import { ImageCache } from '../../services/ImageCache'
import { reportAchievementEvent } from '../../utils/cardApi'
import DownloadManager from '../DownloadManager'

vi.mock('../../services/GlobeStartCache', () => ({
  globeStartLayerUrls: () => [], missingGlobeStartFiles: async () => [], startFilesSize: () => 0,
}))
vi.mock('../../utils/cardApi', () => ({ reportAchievementEvent: vi.fn() }))

let root: Root
let host: HTMLDivElement
const source = { id: 'ancient_nerds', name: 'Ancient Nerds', count: 15, color: '#fff' }
const click = (selector: string) => act(async () => host.querySelector<HTMLElement>(selector)!.click())
const error = () => host.querySelector('[role=alert]')?.textContent

async function render() {
  await act(async () => root.render(<DownloadManager
    isOpen onClose={() => {}} sources={[source]} isOffline={false} onToggleOffline={() => {}} ensureOfflineWorker={null}
  />))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn())
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(OfflineStorage, 'getDownloadState').mockResolvedValue({
    sources: { ancient_nerds: { cached: true, downloadedAt: '', siteCount: 15 } },
    basemapQuality: 'none', basemapQualities: [], empires: [], lastUpdated: '',
  })
  vi.spyOn(OfflineStorage, 'getStorageEstimate').mockResolvedValue({ used: 0, quota: 100 })
  host = document.createElement('div')
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  vi.restoreAllMocks()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('download manager failures', () => {
  it('identifies a failed selection, skips the success event and permits a retry', async () => {
    const download = vi.spyOn(VectorLayerCache, 'downloadLayer')
      .mockRejectedValueOnce(new Error('HTTP 503')).mockResolvedValueOnce()
    await render()
    await click('.dm-item')
    await click('.dm-download-btn')
    expect(error()).toContain('HTTP 503')
    expect(reportAchievementEvent).not.toHaveBeenCalled()
    await click('.dm-download-btn')
    expect(download).toHaveBeenCalledTimes(2)
    expect(error()).toBeUndefined()
    expect(reportAchievementEvent).toHaveBeenCalledWith('offline_downloaded')
  })

  it('reports the count of selected images that were not stored', async () => {
    vi.spyOn(OfflineStorage, 'getImageUrlsForSource').mockResolvedValue(['a', 'b', 'c'])
    vi.spyOn(ImageCache, 'bulkCache').mockResolvedValue(1)
    await render()
    await click('.dm-tab:last-child')
    await click('.dm-download-images-btn')
    expect(error()).toMatch(/2.*3.*images/i)
  })

  it('reports the initial cache inspection failure', async () => {
    vi.mocked(OfflineStorage.getDownloadState).mockRejectedValueOnce(new Error('Storage unavailable'))
    await render()
    expect(error()).toContain('Storage unavailable')
  })

  it('shows a cache-clear failure', async () => {
    vi.spyOn(OfflineStorage, 'clearAllSites').mockRejectedValueOnce(new Error('Read-only storage'))
    await render()
    await click('.dm-clear-btn')
    await click('.dm-confirm-delete')
    expect(error()).toContain('Read-only storage')
  })

  it('clears the images downloaded for offline use together with their sites', async () => {
    vi.spyOn(OfflineStorage, 'clearAllSites').mockResolvedValue()
    vi.spyOn(BasemapCache, 'clearAll').mockResolvedValue()
    vi.spyOn(VectorLayerCache, 'clearAllLayers').mockResolvedValue()
    vi.spyOn(EmpireCache, 'clearAllEmpires').mockResolvedValue()
    vi.spyOn(ImageCache, 'clear').mockResolvedValue()
    await render()
    await click('.dm-clear-btn')
    await click('.dm-confirm-delete')
    expect(ImageCache.clear).toHaveBeenCalledOnce()
  })

  it('prevents a clear from racing an in-progress image download', async () => {
    let finish!: (count: number) => void
    vi.spyOn(OfflineStorage, 'getImageUrlsForSource').mockResolvedValue(['photo.jpg'])
    vi.spyOn(ImageCache, 'bulkCache').mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await render()
    await click('.dm-tab:last-child')
    await click('.dm-download-images-btn')
    const clear = host.querySelector<HTMLButtonElement>('.dm-clear-btn')!
    expect(clear.disabled).toBe(true)
    await act(async () => finish(1))
    expect(clear.disabled).toBe(false)
  })

  it('prevents a new download while the cached sources are being cleared', async () => {
    let finish!: () => void
    vi.spyOn(OfflineStorage, 'clearAllSites').mockImplementation(() => new Promise(resolve => { finish = resolve }))
    vi.spyOn(BasemapCache, 'clearAll').mockRejectedValueOnce(new Error('Read-only storage'))
    await render()
    await click('.dm-tab:last-child')
    await click('.dm-clear-btn')
    await click('.dm-confirm-delete')
    const images = host.querySelector<HTMLButtonElement>('.dm-download-images-btn')!
    expect(images.disabled).toBe(true)
    await act(async () => finish())
    expect(images.disabled).toBe(false)
    expect(error()).toContain('Read-only storage')
  })
})
