import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { EmpireCache } from '../EmpireCache'
import { OfflineStorage } from '../OfflineStorage'
import { VectorLayerCache } from '../VectorLayerCache'

const metadata = '/data/historical/roman/metadata.json'
const boundary = '/data/historical/roman/100.geojson'
const capitals = '/data/historical/capitals.json'
const regions = '/data/historical/regions.json'
const contour = '/data/sea-levels/-150m/contour_50m.json'
const stored = new Map<string, Response>()
const put = vi.fn(async (url: string, response: Response) => { stored.set(url, response) })

beforeEach(() => {
  stored.clear()
  put.mockReset()
  vi.stubGlobal('caches', {
    open: async () => ({
      put, match: async (url: string) => stored.get(url)?.clone(),
      keys: async () => [...stored.keys()].map(url => new Request('https://example.org' + url)),
    }),
    delete: vi.fn(async () => { stored.clear(); return true }),
  })
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.endsWith('metadata.json')) return Response.json({ years: [100], defaultYear: 100 })
    if (url.endsWith('index.json')) return new Response(null, { status: 404 })
    return Response.json({ features: [] })
  }))
  vi.spyOn(OfflineStorage, 'addDownloadedEmpire').mockResolvedValue()
  vi.spyOn(OfflineStorage, 'addDownloadedLayer').mockResolvedValue()
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('downloaded boundaries', () => {
  it('stores the metadata the globe reads before loading a year', async () => {
    await EmpireCache.downloadEmpire('roman')
    expect([...stored.keys()].sort()).toEqual([capitals, regions, boundary, metadata])
    expect(vi.mocked(fetch).mock.calls.map(([url]) => url).sort()).toEqual([capitals, regions, boundary, metadata])
    expect(OfflineStorage.addDownloadedEmpire).toHaveBeenCalledWith('roman')
  })

  it.each([metadata, boundary, capitals, regions])('does not mark an empire cached if %s fails', async failed => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url === failed
      ? new Response(null, { status: 503 }) : Response.json({ years: [100], defaultYear: 100 })))
    await expect(EmpireCache.downloadEmpire('roman')).rejects.toThrow('503')
    expect(OfflineStorage.addDownloadedEmpire).not.toHaveBeenCalled()
  })

  it('rejects a manifest without any year files', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ years: [] })))
    await expect(EmpireCache.downloadEmpire('roman')).rejects.toThrow(/years/)
    expect(OfflineStorage.addDownloadedEmpire).not.toHaveBeenCalled()
  })

  it('only accepts a manifest with a downloadable default year', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ years: [100], defaultYear: 50 }))
    await expect(EmpireCache.downloadEmpire('roman')).rejects.toThrow(/year/i)
    expect(OfflineStorage.addDownloadedEmpire).not.toHaveBeenCalled()
  })

  it('downloads shared city and region files only once across empires', async () => {
    await EmpireCache.downloadEmpire('roman')
    await EmpireCache.downloadEmpire('egyptian')
    for (const url of [capitals, regions]) {
      expect(vi.mocked(fetch).mock.calls.filter(([file]) => file === url)).toHaveLength(1)
    }
  })

  it('propagates a storage failure for an empire boundary', async () => {
    put.mockImplementation(async (url, response) => {
      if (url === boundary) throw new Error('disk full')
      stored.set(url, response)
    })
    await expect(EmpireCache.downloadEmpire('roman')).rejects.toThrow('disk full')
    expect(OfflineStorage.addDownloadedEmpire).not.toHaveBeenCalled()
  })

  it('clears cached boundaries even after the download records were cleared', async () => {
    stored.set(boundary, Response.json({ features: [] }))
    vi.spyOn(OfflineStorage, 'getDownloadState').mockResolvedValue({
      sources: {}, basemapQualities: [], basemapQuality: 'none', empires: [], lastUpdated: '',
    })
    vi.spyOn(OfflineStorage, 'setMetadata').mockResolvedValue()
    await EmpireCache.clearAllEmpires()
    expect(stored.has(boundary)).toBe(false)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('only treats an older download as complete with metadata and every listed boundary', async () => {
    vi.spyOn(OfflineStorage, 'getDownloadState').mockResolvedValue({
      sources: {}, basemapQualities: [], basemapQuality: 'none', empires: ['roman'], lastUpdated: '',
    })
    expect(await EmpireCache.getCachedEmpires()).toEqual([])
    stored.set(metadata, Response.json({ years: [100], defaultYear: 100 }))
    expect(await EmpireCache.getCachedEmpires()).toEqual([])
    stored.set(boundary, Response.json({ features: [] }))
    expect(await EmpireCache.getCachedEmpires()).toEqual([])
    stored.set(capitals, Response.json({}))
    stored.set(regions, Response.json({}))
    expect(await EmpireCache.getCachedEmpires()).toEqual(['roman'])
    stored.set(metadata, new Response('invalid json'))
    expect(await EmpireCache.getCachedEmpires()).toEqual([])
    expect(fetch).not.toHaveBeenCalled()
  })

  it('does not mark paleoshorelines cached after a missing contour', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 404 }))
    await expect(VectorLayerCache.downloadLayer('paleoshorelines')).rejects.toThrow('404')
    expect(OfflineStorage.addDownloadedLayer).not.toHaveBeenCalled()
  })

  it('does not mark paleoshorelines cached after a storage failure', async () => {
    put.mockRejectedValueOnce(new Error('disk full'))
    await expect(VectorLayerCache.downloadLayer('paleoshorelines')).rejects.toThrow('disk full')
    expect(OfflineStorage.addDownloadedLayer).not.toHaveBeenCalled()
  })

  it.each([
    ['a missing file', async () => new Response(null, { status: 503 })],
    ['a lost connection', async () => { throw new TypeError('Failed to fetch') }],
  ])('fetches only the missing sea level again after %s', async (_, failure) => {
    const last = '/data/sea-levels/6m/contour_50m.json'
    const layer = VectorLayerCache.getLayerInfo('paleoshorelines')!
    const reachable = vi.mocked(fetch).getMockImplementation()!
    vi.mocked(fetch).mockImplementation(async url => url === last ? failure() : reachable(url))
    await expect(VectorLayerCache.downloadLayer('paleoshorelines')).rejects.toThrow()
    expect(stored.size).toBe(layer.fileCount - 1)
    expect(OfflineStorage.addDownloadedLayer).not.toHaveBeenCalled()

    vi.mocked(fetch).mockClear().mockImplementation(reachable)
    const progress = vi.fn()
    await VectorLayerCache.downloadLayer('paleoshorelines', progress)
    expect(vi.mocked(fetch).mock.calls).toEqual([[last]])
    expect(stored.size).toBe(layer.fileCount)
    expect(OfflineStorage.addDownloadedLayer).toHaveBeenCalledWith('paleoshorelines')
    // The bar covers what is left to fetch, not the files an earlier attempt stored.
    const share = layer.estimatedSize / layer.fileCount
    expect(progress.mock.calls).toEqual([[share, share]])
  })

  it('only treats older paleoshorelines as complete with every sea level', async () => {
    const state = {
      sources: {}, basemapQualities: [], basemapQuality: 'none' as const, layers: ['paleoshorelines'], empires: [], lastUpdated: '',
    }
    expect(await VectorLayerCache.getCachedLayers(state)).toEqual([])
    await VectorLayerCache.downloadLayer('paleoshorelines')
    expect(await VectorLayerCache.getCachedLayers(state)).toEqual(['paleoshorelines'])
    stored.delete(contour)
    expect(await VectorLayerCache.getCachedLayers(state)).toEqual([])
    await VectorLayerCache.downloadLayer('paleoshorelines')
    expect(await VectorLayerCache.getCachedLayers(state)).toEqual(['paleoshorelines'])
  })

  it('downloads the advertised sea levels and stores the URLs the globe loads', async () => {
    await VectorLayerCache.downloadLayer('paleoshorelines')
    expect(stored.has(contour)).toBe(true)
    expect(stored.has('/data/sea-levels/6m/contour_50m.json')).toBe(true)
    expect(stored.size).toBe(VectorLayerCache.getLayerInfo('paleoshorelines')!.fileCount)
    expect(OfflineStorage.addDownloadedLayer).toHaveBeenCalledWith('paleoshorelines')
  })
})
