/**
 * VectorLayerCache - Handles caching of vector layer GeoJSON files
 * Uses Service Worker cache for GeoJSON data
 */

import { cachedPaths } from './cachedPaths'
import { globeStartLayerUrls } from './GlobeStartCache'
import { OfflineFetch } from './OfflineFetch'
import { OfflineStorage, type DownloadState } from './OfflineStorage'
import { LAYER_CONFIG, getLayerFiles, type VectorLayerKey } from '../config/vectorLayers'
import { VECTOR_LAYER_CACHE } from '../pwa/cacheNames'

export interface VectorLayerInfo {
  id: string
  name: string
  color: string
  fileCount: number
  estimatedSize: number
}

const SEA_LEVELS: number[] = []
for (let level = -150; level <= 6; level++) SEA_LEVELS.push(level)
const CONTOUR_FILES = SEA_LEVELS.map(level => `/data/sea-levels/${level}m/contour_50m.json`)

function isVectorLayerKey(id: string): id is VectorLayerKey {
  return id in LAYER_CONFIG
}

/**
 * The files a layer download fetches, stores and clears: exactly what the globe fetches
 * (getLayerFiles), without the coastline and border start tiers. Those belong to the
 * globe's start files (GlobeStartCache), which every download stores first
 * (DownloadManager.handleDownload), so fetching them here fetched and counted them twice,
 * and clearing a layer must not break the offline start. getCachedLayers still checks
 * every file of getLayerFiles.
 */
function downloadFiles(id: string): string[] {
  if (id === 'paleoshorelines') return CONTOUR_FILES
  if (!isVectorLayerKey(id)) throw new Error(`Unknown layer: ${id}`)
  const startFiles = new Set(globeStartLayerUrls())
  return getLayerFiles(id).filter(url => !startFiles.has(url))
}

/** A globe vector layer and the files its download fetches. */
function globeLayer(id: VectorLayerKey, name: string, color: string, estimatedSize: number): VectorLayerInfo {
  return { id, name, color, fileCount: downloadFiles(id).length, estimatedSize }
}

// Sizes are the sums of the files downloadFiles lists (measured 2026-09-23).
const VECTOR_LAYERS: VectorLayerInfo[] = [
  globeLayer('coastlines', 'Coastlines', '#00e0d0', 34.8 * 1024 * 1024),   // detail 9.8 + hires 25.0 MB (start 1.7: start files)
  globeLayer('countryBorders', 'Country Borders', '#00e0d0', 1.4 * 1024 * 1024),  // detail 1.4 MB (start 0.4: start files)
  globeLayer('rivers', 'Rivers', '#2196f3', 8.2 * 1024 * 1024),    // Natural Earth 110m, 50m, 10m
  globeLayer('lakes', 'Lakes', '#1976d2', 6.0 * 1024 * 1024),      // Natural Earth 110m, 50m, 10m
  globeLayer('coralReefs', 'Coral Reefs', '#ff6b9d', 42.6 * 1024 * 1024),  // 110m, 50m, 10m + labels
  globeLayer('glaciers', 'Glaciers', '#88ddff', 8.3 * 1024 * 1024),  // 110m, 50m, 10m + labels
  {
    id: 'paleoshorelines',
    name: 'Paleoshorelines',
    color: '#C2B280',
    fileCount: CONTOUR_FILES.length,
    estimatedSize: 2.3 * 1024 * 1024 * 1024,  // ~2.3 GB (50m resolution)
  },
  globeLayer('plateBoundaries', 'Plate Boundaries', '#FF6B6B', 0.24 * 1024 * 1024),  // boundaries + labels
]

const CACHE_NAME = VECTOR_LAYER_CACHE

/** The sea levels an offline download still has to fetch. Only downloads store them. */
async function missingContours(): Promise<string[]> {
  const stored = await cachedPaths(await caches.open(CACHE_NAME))
  return CONTOUR_FILES.filter(url => !stored.has(url))
}

class VectorLayerCacheClass {
  /**
   * Get list of available vector layers
   */
  getAvailableLayers(): VectorLayerInfo[] {
    return VECTOR_LAYERS
  }

  /**
   * Get info for a specific layer
   */
  getLayerInfo(layerId: string): VectorLayerInfo | undefined {
    return VECTOR_LAYERS.find(l => l.id === layerId)
  }

  /**
   * Get all sea levels
   */
  getSeaLevels(): number[] {
    return SEA_LEVELS
  }

  /**
   * Download and cache a vector layer. Paleoshorelines (157 files, ~2.3 GB) go on where a
   * failed download stopped: a stored sea level never changes, and the globe reads it from
   * the cache first anyway.
   */
  async downloadLayer(
    layerId: string,
    onProgress?: (loaded: number, total: number) => void
  ): Promise<void> {
    const layer = this.getLayerInfo(layerId)
    if (!layer) throw new Error(`Unknown layer: ${layerId}`)

    const cache = await caches.open(CACHE_NAME)
    // Exactly the URLs the globe fetches. One failed fetch or cache write
    // fails the layer, including the sea-level contours.
    const files = layerId === 'paleoshorelines' ? await missingContours() : downloadFiles(layerId)
    const total = layer.estimatedSize * files.length / layer.fileCount
    let loadedBytes = 0

    for (const [index, url] of files.entries()) {
      const response = await fetch(url)
      if (!response.ok) throw new Error(`Failed to download ${url}: HTTP ${response.status}`)
      const contentLength = response.headers.get('Content-Length')
      const fileSize = contentLength ? parseInt(contentLength, 10) : total / files.length
      await cache.put(url, response)
      loadedBytes += fileSize
      onProgress?.(Math.min(loadedBytes, total), total)
      if ((index + 1) % 30 === 0) await new Promise(r => setTimeout(r, 10))
    }

    // Update offline storage state
    await OfflineStorage.addDownloadedLayer(layerId)
  }

  /**
   * The layers whose offline download is complete: marked downloaded, and for a globe layer
   * every file of getLayerFiles in the cache where offline mode reads it (OfflineFetch, exact
   * URL). A download from before the coastline/border tiers holds coast_hires only, so it is
   * not complete and the Download Manager offers the download again. The same holds for
   * paleoshorelines marked by an earlier download that skipped failed sea levels. `state` is
   * the caller's read of the download state (OfflineContext polls this every 5 s: no second
   * read).
   */
  async getCachedLayers(state: DownloadState): Promise<string[]> {
    const marked = state.layers || []
    const complete = await Promise.all(marked.map(async id => {
      if (id === 'paleoshorelines') return (await missingContours()).length === 0
      if (!isVectorLayerKey(id)) return false
      const cached = await Promise.all(getLayerFiles(id).map(url => OfflineFetch.isCached(url)))
      return cached.every(Boolean)
    }))
    return marked.filter((_, i) => complete[i])
  }

  /**
   * Remove cached layer data
   */
  async clearLayer(layerId: string): Promise<void> {
    const layer = this.getLayerInfo(layerId)
    if (!layer) return

    const cache = await caches.open(CACHE_NAME)

    for (const url of downloadFiles(layerId)) await cache.delete(url)

    await OfflineStorage.removeDownloadedLayer(layerId)
  }

  /**
   * Clear all cached layer data
   */
  async clearAllLayers(): Promise<void> {
    await caches.delete(CACHE_NAME)
    const state = await OfflineStorage.getDownloadState()
    state.layers = []
    await OfflineStorage.setMetadata('download-state', state)
  }

  /**
   * Estimate total size for selected layers
   */
  estimateSize(layerIds: string[]): number {
    return layerIds.reduce((total, id) => {
      const layer = this.getLayerInfo(id)
      return total + (layer?.estimatedSize || 0)
    }, 0)
  }
}

export const VectorLayerCache = new VectorLayerCacheClass()
