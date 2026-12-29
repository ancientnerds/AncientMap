/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { contentService, type ContentSearchResponse } from '../../../../services/connectors'
import { useGalleryData } from '../useGalleryData'
import type { GalleryHookReturn } from '../galleryTypes'

vi.mock('../../../../data/webcams', async importOriginal => ({
  ...await importOriginal<typeof import('../../../../data/webcams')>(),
  fetchWebcams: async () => [],
}))

const empty: ContentSearchResponse = {
  items: [], total_count: 0, sources_searched: [], sources_failed: [],
  items_by_source: {}, search_time_ms: 0, cached: false,
}

let root: Root
let gallery: GalleryHookReturn
let localImages: () => Response
let wikipedia: () => Response | Promise<Response>

function Site() {
  gallery = useGalleryData({
    title: 'Site', siteId: 'site', lat: 10, lng: 10, isOffline: false, initialExpanded: false,
    sourceUrl: 'https://en.wikipedia.org/wiki/Renamed_article',
  })
  return null
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localImages = () => Response.json({ images: [], excluded: [] })
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/wiki-images/')) return localImages()
    if (url.includes('wikipedia.org')) return wikipedia()
    return Response.json(url.includes('/news/') ? { items: [] } : [])
  }))
  vi.spyOn(contentService, 'getContentForSiteTier').mockImplementation(async (_, tier) => tier !== 'tier1' ? empty : {
    ...empty,
    items: [{ id: 'met', title: 'Relief', media_url: 'met.jpg', url: 'https://example.com', content_type: 'photo', source: 'met', relevance_score: 1 }],
    sources_searched: ['met'], items_by_source: { met: 1 }, total_count: 1,
  })
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it.each([404, 429, 503])('shows the museum photos when Wikipedia answers HTTP %i', async status => {
  wikipedia = () => new Response(null, { status })
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems.map(item => item.full)).toEqual(['met.jpg'])
  expect(gallery.heroImageSrc).toBe('met.jpg')
  expect(gallery.tabStatus.photos).toBe('failed')
})

it('shows the museum photos while Wikipedia does not answer', async () => {
  wikipedia = () => new Promise(() => {})
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems.map(item => item.full)).toEqual(['met.jpg'])
  expect(gallery.heroImageSrc).toBe('met.jpg')
})

it.each([
  ['fails', () => new Response(null, { status: 503 })],
  ['is malformed', () => Response.json({})],
])('holds the museum photos back when the exclusion list %s', async (_, answer) => {
  localImages = answer
  wikipedia = () => Response.json({ items: [] })
  await act(async () => root.render(<Site />))
  expect(gallery.photoItems).toEqual([])
  expect(gallery.tabStatus.photos).toBe('failed')
})
