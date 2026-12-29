import { useState, useMemo, useCallback } from 'react'
import type { GalleryTab, UnifiedGalleryItem } from '../types'
import { contentService, type ContentTier } from '../../../services/connectors'
import { fetchSiteImages } from '../../../services/imageService'
import { useTieredFetch } from './useTieredFetch'
import { useGalleryRequest } from './useGalleryRequest'
import { dedupePhotos, selectCurrentItems, toSketchfabModel } from './galleryUtils'
import type { GalleryHookReturn, HeroImage } from './galleryTypes'

interface UseEmpireGalleryDataOptions {
  empireId?: string
  empireName: string
  periodName?: string | null
  wikiThumbnail?: string | null
  isOffline: boolean
}

export function useEmpireGalleryData({
  empireId,
  empireName,
  periodName,
  wikiThumbnail,
  isOffline
}: UseEmpireGalleryDataOptions): GalleryHookReturn {
  const [activeGalleryTab, setActiveGalleryTab] = useState<GalleryTab>('photos')
  const [isGalleryExpanded, setIsGalleryExpanded] = useState(false)

  const loadImages = useCallback(async (signal: AbortSignal) => {
    const { wikipedia } = await fetchSiteImages(empireName)
    if (wikipedia.length || !periodName || periodName === empireName || signal.aborted) return wikipedia
    return (await fetchSiteImages(periodName)).wikipedia
  }, [empireName, periodName])
  const wiki = useGalleryRequest(empireName && !isOffline ? loadImages : null)
  const wikiImages = wiki.data ?? []

  const fetchFn = useCallback(
    (tier: ContentTier) => contentService.getContentForEmpireTier({
      empireId: empireId!, empireName, periodName: periodName || undefined, limit: 100,
    }, tier),
    [empireId, empireName, periodName]
  )

  const tiered = useTieredFetch(fetchFn, !!empireId && !!empireName && !isOffline, wiki.status)

  // Wikipedia images as UnifiedGalleryItems
  const wikiGallery: UnifiedGalleryItem[] = useMemo(() =>
    wikiImages.map((img, i) => ({
      id: `wiki-${i}`,
      thumb: img.thumb,
      full: img.full,
      title: img.title,
      source: 'wikipedia' as const,
      original: { photographer: img.author, wikimediaUrl: img.sourceUrl, license: img.license }
    })),
    [wikiImages]
  )

  const photoItems = useMemo(
    () => dedupePhotos(wikiGallery, tiered.grouped.photos),
    [wikiGallery, tiered.grouped.photos]
  )

  const videoItems = tiered.grouped.videos
  const mapItems = tiered.grouped.maps
  const sketchfabItems = tiered.grouped['3dmodels']
  const artifactItems = tiered.grouped.artifacts
  const bookItems = tiered.grouped.books
  const paperItems = tiered.grouped.papers
  const allItems = { ...tiered.grouped, photos: photoItems }
  const currentItems = useMemo(
    () => selectCurrentItems(activeGalleryTab, allItems),
    [activeGalleryTab, photoItems, videoItems, mapItems, sketchfabItems, artifactItems, bookItems, paperItems]
  )

  // Hero: wikiImages → wikiThumbnail → connector photo
  const heroImage: HeroImage | null = useMemo(() => {
    if (wikiImages.length > 0) {
      const first = wikiImages[0]
      return {
        id: 'wiki-0', thumb: first.thumb, full: first.full,
        title: first.title || '', photographer: first.author,
        wikimediaUrl: first.sourceUrl, license: first.license
      }
    }
    if (wikiThumbnail) {
      return { id: 'wiki-summary', thumb: wikiThumbnail, full: wikiThumbnail, title: empireName }
    }
    if (photoItems.length === 0) return null
    const first = photoItems[0]
    const orig = first.original as Record<string, unknown>
    return {
      id: first.id, thumb: first.thumb, full: first.full, title: first.title || '',
      photographer: (orig?.creator as string) || (orig?.photographer as string),
      wikimediaUrl: (orig?.url as string) || (orig?.wikimediaUrl as string),
      license: orig?.license as string
    }
  }, [wikiImages, wikiThumbnail, empireName, photoItems])

  const heroImageSrc = heroImage?.full

  const sketchfabModels = useMemo(() => sketchfabItems.map(toSketchfabModel), [sketchfabItems])

  return {
    activeGalleryTab, setActiveGalleryTab,
    isGalleryExpanded, setIsGalleryExpanded,
    sketchfabCategoryFilter: false,
    setSketchfabCategoryFilter: () => {},
    photoItems, videoItems, mapItems, sketchfabItems, artifactItems, bookItems, paperItems, referenceItems: [],
    webcamItems: [],
    storiesItems: [],

    currentItems,
    ...tiered,
    isLoadingWebcams: false,
    isLoadingReferences: false,
    isLoadingStories: false,
    heroImage, heroImageSrc,
    setHeroImageSrc: undefined,
    sketchfabModels,
  }
}
