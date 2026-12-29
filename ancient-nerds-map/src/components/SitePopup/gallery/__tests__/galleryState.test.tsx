/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { contentService, type ContentSearchResponse } from '../../../../services/connectors'
import { fetchLocalImages, fetchWikipediaImages } from '../../../../services/imageService'
import { fetchWebcams } from '../../../../data/webcams'
import { useEmpireGalleryData } from '../useEmpireGalleryData'
import { useGalleryData } from '../useGalleryData'
import type { GalleryHookReturn } from '../galleryTypes'
import { GalleryContent } from '../GalleryContent'

vi.mock('../../../../data/webcams', async importOriginal => ({
  ...await importOriginal<typeof import('../../../../data/webcams')>(),
  fetchWebcams: vi.fn(),
}))
vi.mock('../../../../services/imageService', () => ({ fetchLocalImages: vi.fn(), fetchWikipediaImages: vi.fn() }))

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

const photo: ContentSearchResponse = {
  ...empty,
  items: [{ id: 'met', title: 'Relief', media_url: 'met.jpg', url: 'https://example.com', content_type: 'photo', source: 'met', relevance_score: 1 }],
  sources_searched: ['met'], items_by_source: { met: 1 }, total_count: 1,
}

function Site({ title = 'Site', lat = 0, lng = 10, isOffline = false }) {
  gallery = useGalleryData({ title, siteId: 'site', lat, lng, isOffline, initialExpanded: false })
  return null
}

function Empire({ periodName = 'Early', isOffline = false }) {
  gallery = useEmpireGalleryData({ empireId: 'empire', empireName: 'Empire', periodName, isOffline })
  return null
}

function SiteModels() {
  gallery = useGalleryData({ title: 'Site', siteId: 'site', lat: 0, lng: 10, isOffline: false, initialExpanded: false })
  return (
    <GalleryContent {...gallery} activeTab="3dmodels" items={gallery.sketchfabItems} isOffline={false}
      isLoading={gallery.isLoadingModels} isExpanded={false} onItemClick={() => {}}
      onSketchfabCategoryFilterChange={gallery.setSketchfabCategoryFilter} />
  )
}

const filterButton = () => document.querySelector<HTMLButtonElement>('.gallery-3d-filter-btn')

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url.includes('/news/') ? { items: [] } : [])))
  vi.spyOn(contentService, 'getContentForSiteTier').mockResolvedValue(empty)
  vi.spyOn(contentService, 'getContentForEmpireTier').mockResolvedValue(empty)
  vi.mocked(fetchLocalImages).mockResolvedValue(null)
  vi.mocked(fetchWikipediaImages).mockResolvedValue([])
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
  expect(fetchLocalImages).not.toHaveBeenCalled()
  await act(async () => root.render(<Site />))
  expect(fetchLocalImages).toHaveBeenCalledTimes(1)
  expect(fetchWikipediaImages).toHaveBeenCalledTimes(1)
})

describe('when the connection drops', () => {
  const byTier = async (_: unknown, tier: string) =>
    tier === 'tier1' ? photo : tier === 'tier3' ? model('statue') : empty
  const shown = () => ({
    photos: gallery.photoItems.map(item => item.full),
    hero: gallery.heroImageSrc,
    models: gallery.sketchfabModels.map(item => item.uid),
    stories: gallery.storiesItems.map(item => item.id),
    references: gallery.referenceItems.map(item => item.url),
    webcams: gallery.webcamItems.map(item => item.id),
    sources: gallery.itemsBySource,
  })
  const requests = () => vi.mocked(fetch).mock.calls.length
    + vi.mocked(fetchLocalImages).mock.calls.length + vi.mocked(fetchWikipediaImages).mock.calls.length
    + vi.mocked(fetchWebcams).mock.calls.length
    + vi.mocked(contentService.getContentForSiteTier).mock.calls.length
    + vi.mocked(contentService.getContentForEmpireTier).mock.calls.length

  beforeEach(() => {
    vi.mocked(contentService.getContentForSiteTier).mockImplementation(byTier)
    vi.mocked(contentService.getContentForEmpireTier).mockImplementation(byTier)
    vi.mocked(fetchWebcams).mockResolvedValue([{
      id: 'near', skylineId: 'near', name: 'Camera', slug: 'camera', lat: 0, lon: 10, region: '', flag: '', timezone: 'UTC',
    }])
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url.includes('/news/')
      ? { items: [{ id: 'story' }] }
      : [{ url: 'https://library.example/', title: 'Book', domain: 'library.example', snippet: null, source_types: [] }])))
  })

  it('keeps the loaded site gallery and does not request it a second time', async () => {
    await act(async () => root.render(<Site />))
    const loaded = shown()
    const sent = requests()
    expect(loaded).toEqual({
      photos: ['met.jpg'], hero: 'met.jpg', models: ['statue'], stories: ['story'],
      references: ['https://library.example/'], webcams: ['webcam-near'], sources: { met: 1, statue: 1 },
    })
    await act(async () => root.render(<Site isOffline />))
    expect(shown()).toEqual(loaded)
    await act(async () => root.render(<Site />))
    expect(shown()).toEqual(loaded)
    expect(requests()).toBe(sent)
  })

  it('keeps the loaded empire gallery and does not request it a second time', async () => {
    vi.mocked(fetchWikipediaImages).mockResolvedValue([{ id: 'coin', full: 'coin.jpg', thumb: 'coin.jpg', source: 'wikipedia' }])
    await act(async () => root.render(<Empire />))
    const loaded = shown()
    const sent = requests()
    expect(loaded).toMatchObject({ photos: ['coin.jpg', 'met.jpg'], hero: 'coin.jpg', models: ['statue'] })
    await act(async () => root.render(<Empire isOffline />))
    expect(shown()).toEqual(loaded)
    await act(async () => root.render(<Empire />))
    expect(shown()).toEqual(loaded)
    expect(requests()).toBe(sent)
  })

  it('does not show the previous search under a new title', async () => {
    await act(async () => root.render(<Site />))
    await act(async () => root.render(<Site title="Renamed" isOffline />))
    expect(gallery.photoItems).toEqual([])
    expect(gallery.sketchfabModels).toEqual([])
  })

  it('asks again for what had failed or was still loading once it is back', async () => {
    vi.mocked(fetchWikipediaImages).mockRejectedValueOnce(new Error('Images unavailable'))
    vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (params, tier) =>
      tier === 'tier3' ? new Promise<ContentSearchResponse>(() => {}) : byTier(params, tier))
    await act(async () => root.render(<Site />))
    expect(gallery.tabStatus).toMatchObject({ photos: 'failed', '3dmodels': 'loading' })
    vi.mocked(contentService.getContentForSiteTier).mockImplementation(byTier)
    await act(async () => root.render(<Site isOffline />))
    expect(gallery.tabStatus).toMatchObject({ '3dmodels': 'idle' })
    await act(async () => root.render(<Site />))
    expect(gallery.tabStatus).toMatchObject({ photos: 'ready', '3dmodels': 'ready' })
    expect(shown()).toMatchObject({ photos: ['met.jpg'], models: ['statue'] })
  })
})

it('lets the visitor take the model filter off again after the filtered search failed', async () => {
  vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (params, tier) => {
    if (tier !== 'tier3') return empty
    return params.sketchfabCategoryFilter ? { ...empty, sources_failed: ['sketchfab'] } : model('statue')
  })
  await act(async () => root.render(<SiteModels />))
  expect(document.querySelectorAll('.gallery-item')).toHaveLength(1)
  await act(async () => filterButton()!.click())
  expect(document.body.textContent).toMatch(/unavailable/i)
  expect(document.body.textContent).not.toMatch(/no 3dmodels found/i)
  expect(filterButton()?.classList.contains('active')).toBe(true)
  await act(async () => filterButton()!.click())
  expect(document.querySelectorAll('.gallery-item')).toHaveLength(1)
  expect(document.querySelectorAll('.gallery-3d-filter-btn')).toHaveLength(1)
})

it('clears the previous period hero when the new period has no images', async () => {
  vi.mocked(fetchWikipediaImages).mockImplementation(async name =>
    name === 'Early' ? [{ id: 'early', full: 'old.jpg', thumb: 'old.jpg', source: 'wikipedia' }] : [])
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
  vi.mocked(fetchWikipediaImages).mockResolvedValue([{ id: 'old', full: 'old.jpg', thumb: 'old.jpg', author: 'Old', source: 'wikipedia' }])
  await act(async () => root.render(<Site />))
  expect(gallery.heroImage?.photographer).toBe('Old')
  act(() => gallery.setHeroImageSrc!('new.jpg'))
  expect(gallery.heroImageSrc).toBe('new.jpg')
  expect(gallery.heroImage).toBeNull()
})

it('does not show soft-deleted connector photos while waiting for the exclusion list', async () => {
  let finish!: (value: Awaited<ReturnType<typeof fetchLocalImages>>) => void
  vi.mocked(fetchLocalImages).mockReturnValue(new Promise(resolve => { finish = resolve }))
  vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (_, tier) => tier !== 'tier1' ? empty : {
    ...empty,
    items: [{ id: 'old', title: 'Old', media_url: 'deleted.jpg', url: 'https://example.com', content_type: 'photo', source: 'example', relevance_score: 1 }],
  })
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems).toEqual([])
  await act(async () => finish({ images: [], excluded: ['deleted.jpg'] }))
  expect(gallery.photoItems).toEqual([])
})

it.each([
  ['failed', () => Promise.reject(new Error('Wikipedia unavailable'))],
  ['loading', () => new Promise<never>(() => {})],
] as const)('shows the photos of the other sources while the Wikipedia request is %s', async (status, answer) => {
  vi.mocked(fetchWikipediaImages).mockImplementation(answer)
  vi.mocked(contentService.getContentForSiteTier).mockImplementation(async (_, tier) => tier === 'tier1' ? photo : empty)
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems.map(item => item.full)).toEqual(['met.jpg'])
  expect(gallery.heroImageSrc).toBe('met.jpg')
  expect(gallery.tabStatus.photos).toBe(status)
})

it.each(['stories', 'references', 'webcams', 'videos', 'photos'] as const)(
  'distinguishes unavailable %s from a successful empty result', async tab => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 503 })))
    vi.mocked(fetchWebcams).mockRejectedValue(new Error('Webcams unavailable'))
    vi.mocked(fetchLocalImages).mockRejectedValue(new Error('Images unavailable'))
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
