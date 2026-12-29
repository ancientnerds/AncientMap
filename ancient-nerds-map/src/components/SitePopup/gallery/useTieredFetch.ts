import { useCallback, useMemo } from 'react'
import {
  CONTENT_TIERS,
  getTabForContentType,
  groupByTab,
  type ContentTier,
  type ContentSearchResponse,
} from '../../../services/connectors'
import type { GalleryTab } from '../types'
import { useGalleryRequest, type GalleryStatus } from './useGalleryRequest'

type FetchTier = (tier: ContentTier) => Promise<ContentSearchResponse>

function useTier(fetchFn: FetchTier | null, tier: ContentTier, isOffline: boolean) {
  const request = useCallback(async () => {
    const response = await fetchFn!(tier)
    if (!Array.isArray(response.items) || !Array.isArray(response.sources_searched)
      || !Array.isArray(response.sources_failed) || !response.items_by_source
      || !Number.isFinite(response.search_time_ms)) throw new Error('Invalid connector response')
    return response
  }, [tier, fetchFn])
  return useGalleryRequest(fetchFn && request, isOffline)
}

// A tier can supply several tabs. Use the same content mapping for sites and empires.
export function useTieredFetch(fetchFn: FetchTier | null, isOffline: boolean, wikiStatus: GalleryStatus) {
  const tier1 = useTier(fetchFn, 'tier1', isOffline)
  const tier2 = useTier(fetchFn, 'tier2', isOffline)
  const tier3 = useTier(fetchFn, 'tier3', isOffline)
  const tier4 = useTier(fetchFn, 'tier4', isOffline)

  return useMemo(() => {
    const tiers = { tier1, tier2, tier3, tier4 }
    const tabStatus: Partial<Record<GalleryTab, GalleryStatus>> = {}
    const results: ContentSearchResponse[] = []
    const itemsBySource: Record<string, number> = {}

    for (const tier of Object.keys(tiers) as ContentTier[]) {
      const { status, data } = tiers[tier]
      for (const type of CONTENT_TIERS[tier].types) {
        tabStatus[getTabForContentType(type)] = data?.sources_failed.length ? 'failed' : status
      }
      if (!data) continue
      results.push(data)
      for (const [source, count] of Object.entries(data.items_by_source)) {
        itemsBySource[source] = (itemsBySource[source] ?? 0) + count
      }
    }

    if (wikiStatus === 'loading' || tabStatus.photos === 'loading') tabStatus.photos = 'loading'
    else if (wikiStatus === 'failed') tabStatus.photos = 'failed'

    return {
      grouped: groupByTab(results.flatMap(result => result.items)),
      tabStatus,
      isLoadingImages: tabStatus.photos === 'loading',
      isLoadingVideos: tabStatus.videos === 'loading',
      isLoadingMaps: tabStatus.maps === 'loading',
      isLoadingModels: tabStatus['3dmodels'] === 'loading',
      isLoadingArtifacts: tabStatus.artifacts === 'loading',
      isLoadingBooks: tabStatus.books === 'loading',
      isLoadingPapers: tabStatus.papers === 'loading',
      isLoading: Object.values(tiers).some(tier => tier.status === 'loading'),
      sourcesSearched: [...new Set(results.flatMap(result => result.sources_searched))],
      sourcesFailed: [...new Set(results.flatMap(result => result.sources_failed))],
      itemsBySource,
      searchTimeMs: Math.max(0, ...results.map(result => result.search_time_ms)),
    }
  }, [tier1, tier2, tier3, tier4, wikiStatus])
}
