import { useState, useMemo, useCallback } from 'react'
import type { GalleryImage } from '../../ImageGallery'
import type { GalleryTab, UnifiedGalleryItem } from '../types'
import { contentService, type ContentTier } from '../../../services/connectors'
import { fetchLocalImages, fetchWikipediaImages } from '../../../services/imageService'
import { config } from '../../../config'
import { validCoordinatePair } from '../../../utils/coordinateParser'
import { useTieredFetch } from './useTieredFetch'
import { useWebcamData } from './useWebcamData'
import { dedupePhotos, selectCurrentItems, toSketchfabModel } from './galleryUtils'
import type { GalleryHookReturn } from './galleryTypes'
import { useGalleryRequest } from './useGalleryRequest'
import type { LibrarySource } from '../../../types/library'
import type { NewsItemData } from '../../../types/news'

interface ReferenceSource {
  url: string
  title: string
  domain: string
  snippet?: string
  kind?: string
}

interface UseGalleryDataOptions {
  siteId?: string
  title: string
  location?: string
  lat: number
  lng: number
  sourceUrl?: string
  thumbnailUrl?: string
  isOffline: boolean
  referenceLinks?: { url: string; title: string; domain: string; kind: string }[]
  /** Start in the expanded (multi-row grid) layout instead of the one-row strip. */
  initialExpanded: boolean
}

export function useGalleryData({
  siteId,
  title,
  location,
  lat,
  lng,
  sourceUrl,
  thumbnailUrl,
  isOffline,
  referenceLinks,
  initialExpanded,
}: UseGalleryDataOptions): GalleryHookReturn {
  const [activeGalleryTab, setActiveGalleryTab] = useState<GalleryTab>('photos')
  const [isGalleryExpanded, setIsGalleryExpanded] = useState(initialExpanded)
  const [sketchfabCategoryFilter, setSketchfabCategoryFilter] = useState(false)

  const [heroImageOverride, setHeroImageOverride] = useState<string | null>(null)
  const [imageRevision, setImageRevision] = useState(0)
  const refreshImages = useCallback(() => {
    setHeroImageOverride(null)
    setImageRevision(version => version + 1)
  }, [])
  const loadLocalImages = useCallback(() => fetchLocalImages(siteId!), [siteId, imageRevision])
  const local = useGalleryRequest(siteId ? loadLocalImages : null, isOffline)
  // Wikipedia supplies the pictures only of a site without own ones and exclusions.
  const needsWikipedia = local.status === 'ready' && !local.data
  const loadWikipediaImages = useCallback(() => fetchWikipediaImages(title, sourceUrl), [title, sourceUrl])
  const wikipedia = useGalleryRequest(needsWikipedia ? loadWikipediaImages : null, isOffline)
  const siteImages = local.data ? local.data.images : wikipedia.data
  const wikiImages = useMemo<GalleryImage[]>(() => siteImages?.map(img => ({
    thumb: img.thumb,
    full: img.full,
    title: img.title,
    photographer: img.author,
    photographerUrl: img.authorUrl,
    wikimediaUrl: img.sourceUrl,
    originalUrl: img.originalUrl,
    license: img.license,
    source: 'wikipedia' as const,
  })) ?? [], [siteImages])

  const hasCoordinates = validCoordinatePair(lat, lng)
  const fetchFn = useCallback(
    (tier: ContentTier) => contentService.getContentForSiteTier({
      name: title,
      location: location || undefined,
      lat: hasCoordinates ? lat : undefined,
      lon: hasCoordinates ? lng : undefined,
      source_url: sourceUrl,
      limit: 200,
      sketchfabCategoryFilter,
    }, tier),
    [title, location, lat, lng, hasCoordinates, sourceUrl, sketchfabCategoryFilter]
  )

  const tiered = useTieredFetch(siteId ? fetchFn : null, isOffline, needsWikipedia ? wikipedia.status : local.status)
  const webcams = useWebcamData({ lat, lng, isOffline })
  const webcamItems = webcams.data ?? []

  const loadStories = useCallback(async (signal: AbortSignal) => {
    const response = await fetch(`${config.api.baseUrl}/news/feed?site_id=${encodeURIComponent(siteId!)}&page_size=20&sort=significance`, { signal })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const data: { items: NewsItemData[] } = await response.json()
    if (!Array.isArray(data.items)) throw new Error('Invalid story response')
    return data.items
  }, [siteId])
  const stories = useGalleryRequest(siteId ? loadStories : null, isOffline)

  // Merge Wikipedia images with backend photos (deduped)
  const wikiItems: UnifiedGalleryItem[] = useMemo(() =>
    wikiImages.map((img, i) => ({
      id: `wiki-${i}`,
      thumb: img.thumb,
      full: img.full,
      title: img.title,
      source: 'wikipedia' as const,
      original: img
    })),
    [wikiImages]
  )

  // Don't display connector photos until soft-deleted URLs can be excluded.
  const photoItems = useMemo(
    () => local.status === 'ready' ? dedupePhotos(wikiItems, tiered.grouped.photos, local.data?.excluded) : [],
    [wikiItems, tiered.grouped.photos, local]
  )

  const videoItems = tiered.grouped.videos
  const mapItems = tiered.grouped.maps
  const sketchfabItems = tiered.grouped['3dmodels']
  const artifactItems = tiered.grouped.artifacts
  const bookItems = tiered.grouped.books
  const paperItems = tiered.grouped.papers
  // References: fetch from library API (covers stories, journals, research, site citations)
  const loadReferences = useCallback(async (signal: AbortSignal) => {
    const response = await fetch(`${config.api.baseUrl}/library/by-site/${encodeURIComponent(siteId!)}`, { signal })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const items: LibrarySource[] = await response.json()
    return items.map(s => ({
      url: s.url,
      title: s.title,
      domain: s.domain || '',
      snippet: s.snippet || undefined,
      kind: s.source_types?.join(', ') || undefined,
    }))
  }, [siteId])
  const libraryRefs = useGalleryRequest(siteId ? loadReferences : null, isOffline)

  // Merge library results with site's own referenceLinks, deduped by URL
  const referenceItems: ReferenceSource[] = useMemo(() => {
    const seen = new Set<string>()
    const refs: ReferenceSource[] = []
    const add = (r: ReferenceSource) => {
      const key = r.url.toLowerCase()
      if (seen.has(key)) return
      seen.add(key)
      refs.push(r)
    }
    // Site's own reference links first (web-searched, high relevance)
    if (referenceLinks) {
      for (const r of referenceLinks) add({ url: r.url, title: r.title, domain: r.domain, kind: r.kind })
    }
    // Library sources (stories + journals + research + site citations)
    for (const r of libraryRefs.data ?? []) add(r)
    return refs
  }, [referenceLinks, libraryRefs.data])

  const allItems = { ...tiered.grouped, photos: photoItems, webcams: webcamItems }
  const currentItems = selectCurrentItems(activeGalleryTab, allItems)

  const sketchfabModels = useMemo(() => sketchfabItems.map(toSketchfabModel), [sketchfabItems])

  const wikiHero = wikiImages[0] || null
  // Curated thumbnail (card image) takes priority to avoid hero swap on popup open
  // heroImageOverride takes top priority (user just set a new hero via lightbox)
  const heroImageSrc = heroImageOverride || thumbnailUrl || wikiHero?.full || photoItems[0]?.full
  // Only attach wiki metadata when the displayed hero is actually from wiki images
  const heroImage = (!thumbnailUrl && wikiHero && heroImageSrc === wikiHero.full) ? {
    thumb: wikiHero.thumb,
    full: wikiHero.full,
    title: wikiHero.title,
    photographer: wikiHero.photographer,
    wikimediaUrl: wikiHero.wikimediaUrl,
    license: wikiHero.license,
  } : null

  return {
    activeGalleryTab, setActiveGalleryTab,
    isGalleryExpanded, setIsGalleryExpanded,
    sketchfabCategoryFilter, setSketchfabCategoryFilter,
    ...tiered,
    photoItems, videoItems, mapItems, sketchfabItems, artifactItems, bookItems, paperItems, referenceItems, webcamItems,
    storiesItems: stories.data ?? [],
    currentItems,
    tabStatus: { ...tiered.tabStatus, webcams: webcams.status, references: libraryRefs.status, stories: stories.status },
    isLoadingWebcams: webcams.status === 'loading',
    isLoadingReferences: libraryRefs.status === 'loading',
    isLoadingStories: stories.status === 'loading',
    heroImage,
    heroImageSrc,
    setHeroImageSrc: setHeroImageOverride,
    refreshImages,
    sketchfabModels,
  }
}
