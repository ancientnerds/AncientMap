/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { contentService, type ContentSearchResponse } from '../../../../services/connectors'
import { fetchSiteImages } from '../../../../services/imageService'
import { fetchWebcams } from '../../../../data/webcams'
import { useEmpireGalleryData } from '../useEmpireGalleryData'
import { useGalleryData } from '../useGalleryData'
import type { GalleryHookReturn } from '../galleryTypes'
import { GalleryContent } from '../GalleryContent'

vi.mock('../../../../data/webcams', async importOriginal => ({
  ...await importOriginal<typeof import('../../../../data/webcams')>(),
  fetchWebcams: vi.fn(),
}))
vi.mock('../../../../services/imageService', () => ({ fetchSiteImages: vi.fn() }))

let root: Root
let gallery: GalleryHookReturn
const empty: ContentSearchResponse = {
  items: [], total_count: 0, sources_searched: [], sources_failed: [],
  items_by_source: {}, search_time_ms: 0, cached: false,
}

function model(id: string): ContentSearchResponse {
  return {
    ...empty,
    items: [{ id, title: id, url: 'https://example.com', source: id, content_type: 'model_3d', relevance_score: 1 }],
    sources_searched: [id], items_by_source: { [id]: 1 }, total_count: 1,
  }
}

function Site({ title = 'Site', lat = 0, lng = 10, isOffline = false }) {
  gallery = useGalleryData({ title, siteId: 'site', lat, lng, isOffline, initialExpanded: false })
  return null
}

function Empire({ periodName = 'Early' }) {
  gallery = useEmpireGalleryData({ empireId: 'empire', empireName: 'Empire', periodName, isOffline: false })
  return null
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url.includes('/news/') ? { items: [] } : [])))
  vi.spyOn(contentService, 'getContentForSiteTier').mockResolvedValue(empty)
  vi.spyOn(contentService, 'getContentForEmpireTier').mockResolvedValue(empty)
  vi.mocked(fetchSiteImages).mockResolvedValue({ wikipedia: [], europeana: [], excludedUrls: [] })
  vi.mocked(fetchWebcams).mockResolvedValue([])
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('searches for webcams at a real zero latitude and longitude', async () => {
  vi.mocked(fetchWebcams).mockResolvedValue([{
    id: 'zero', skylineId: 'zero', name: 'Camera', slug: 'camera',
    lat: 0, lon: 0, region: '', flag: '', timezone: 'UTC',
  }])
  await act(async () => root.render(<Site lng={0} />))
  expect(gallery.webcamItems.map(item => item.id)).toEqual(['webcam-zero'])
})

it('keeps unknown coordinates out of connector requests', async () => {
  await act(async () => root.render(<Site lat={NaN} lng={NaN} />))
  expect(contentService.getContentForSiteTier).toHaveBeenCalledWith(
    expect.objectContaining({ lat: undefined, lon: undefined }), 'tier1',
  )
  expect(fetchWebcams).not.toHaveBeenCalled()
})

it('ignores a previous model filter response including its source counts', async () => {
  let finish!: (value: ContentSearchResponse) => void
  vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (params, tier) => {
    if (tier !== 'tier3') return empty
    if (params.sketchfabCategoryFilter) return model('current')
    return new Promise(resolve => { finish = resolve })
  })
  await act(async () => root.render(<Site />))
  await act(async () => gallery.setSketchfabCategoryFilter(true))
  await act(async () => finish(model('old')))
  expect(gallery.sketchfabModels.map(item => item.uid)).toEqual(['current'])
  expect(gallery.itemsBySource).toEqual({ current: 1 })
})

it('refreshes Wikipedia images after reconnecting to the same site', async () => {
  await act(async () => root.render(<Site isOffline />))
  expect(fetchSiteImages).not.toHaveBeenCalled()
  await act(async () => root.render(<Site />))
  expect(fetchSiteImages).toHaveBeenCalledTimes(1)
})

it('clears the previous period hero when the new period has no images', async () => {
  vi.mocked(fetchSiteImages).mockImplementation(async name => ({
    wikipedia: name === 'Early' ? [{ id: 'early', full: 'old.jpg', thumb: 'old.jpg', source: 'wikipedia' }] : [],
    europeana: [], excludedUrls: [],
  }))
  await act(async () => root.render(<Empire />))
  expect(gallery.heroImageSrc).toBe('old.jpg')
  await act(async () => root.render(<Empire periodName="Late" />))
  expect(gallery.heroImageSrc).toBeUndefined()
})

it('shows video loading for the video tier only on empire galleries', async () => {
  vi.mocked(contentService.getContentForEmpireTier).mockImplementation(async (_, tier) =>
    tier === 'tier2' ? new Promise<ContentSearchResponse>(() => {}) : empty,
  )
  await act(async () => root.render(<Empire />))
  expect(gallery.isLoadingVideos).toBe(true)
  expect(gallery.isLoadingModels).toBe(false)
})

it('does not pass the previous hero attribution to its replacement', async () => {
  vi.mocked(fetchSiteImages).mockResolvedValue({
    wikipedia: [{ id: 'old', full: 'old.jpg', thumb: 'old.jpg', author: 'Old', source: 'wikipedia' }],
    europeana: [], excludedUrls: [],
  })
  await act(async () => root.render(<Site />))
  expect(gallery.heroImage?.photographer).toBe('Old')
  act(() => gallery.setHeroImageSrc!('new.jpg'))
  expect(gallery.heroImageSrc).toBe('new.jpg')
  expect(gallery.heroImage).toBeNull()
})

it('does not show soft-deleted connector photos while waiting for the exclusion list', async () => {
  let finish!: (value: Awaited<ReturnType<typeof fetchSiteImages>>) => void
  vi.mocked(fetchSiteImages).mockReturnValue(new Promise(resolve => { finish = resolve }))
  vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (_, tier) => tier !== 'tier1' ? empty : {
    ...empty,
    items: [{ id: 'old', title: 'Old', media_url: 'deleted.jpg', url: 'https://example.com', content_type: 'photo', source: 'example', relevance_score: 1 }],
  })
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems).toEqual([])
  await act(async () => finish({ wikipedia: [], europeana: [], excludedUrls: ['deleted.jpg'] }))
  expect(gallery.photoItems).toEqual([])
})

it.each(['stories', 'references', 'webcams', 'videos', 'photos'] as const)(
  'distinguishes unavailable %s from a successful empty result', async tab => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 503 })))
    vi.mocked(fetchWebcams).mockRejectedValue(new Error('Webcams unavailable'))
    vi.mocked(fetchSiteImages).mockRejectedValue(new Error('Images unavailable'))
    vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (_, tier) => {
      if (tier === 'tier2') throw new Error('Videos unavailable')
      return empty
    })
    await act(async () => root.render(<Site lat={10} />))
    await act(async () => gallery.setActiveGalleryTab(tab))
    await act(async () => root.render(
      <GalleryContent {...gallery} activeTab={tab} items={gallery.currentItems} isOffline={false}
        isExpanded={false} onItemClick={() => {}} />,
    ))
    expect(document.body.textContent).toMatch(/unavailable/i)
  },
)
