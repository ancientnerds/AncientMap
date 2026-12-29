/**
 * EmpireCache - Handles caching of historical empire boundary GeoJSON files
 * Uses Service Worker cache for GeoJSON data
 */

import { EMPIRES, getEmpireById, type EmpireConfig } from '../config/empireData'
import { hasBoundaryYears } from '../data/empireBoundaries'
import { OfflineStorage, type DownloadState } from './OfflineStorage'

const CACHE_NAME = 'historical-data'
const HISTORICAL_BASE_PATH = '/data/historical'
const SHARED_FILES = [`${HISTORICAL_BASE_PATH}/capitals.json`, `${HISTORICAL_BASE_PATH}/regions.json`]
const metadataUrl = (id: string) => `${HISTORICAL_BASE_PATH}/${id}/metadata.json`
const yearUrl = (id: string, year: number) => `${HISTORICAL_BASE_PATH}/${id}/${year}.geojson`

async function fetchFile(url: string): Promise<Response> {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`Failed to download ${url}: HTTP ${response.status}`)
  return response
}

class EmpireCacheClass {
  /**
   * Get list of available empires
   */
  getAvailableEmpires(): EmpireConfig[] {
    return EMPIRES
  }

  /**
   * Get empires grouped by region
   */
  getEmpiresByRegion(): Record<string, EmpireConfig[]> {
    const grouped: Record<string, EmpireConfig[]> = {}
    for (const empire of EMPIRES) {
      if (!grouped[empire.region]) {
        grouped[empire.region] = []
      }
      grouped[empire.region].push(empire)
    }
    return grouped
  }

  /**
   * Get info for a specific empire
   */
  getEmpireInfo(empireId: string): EmpireConfig | undefined {
    return getEmpireById(empireId)
  }

  /**
   * The globe reads metadata.json first to choose a year and draw the boundary.
   * It needs the metadata itself in the cache as well as the listed files.
   */
  async getAvailableYears(empireId: string, cache?: Cache): Promise<number[]> {
    const url = metadataUrl(empireId)
    const response = await fetchFile(url)
    const metadata = await response.clone().json()
    if (!hasBoundaryYears(metadata)) throw new Error(`Missing or invalid years in ${url}`)
    if (cache) await cache.put(url, response)
    return metadata.years
  }

  /**
   * Download and cache all data for an empire
   */
  async downloadEmpire(
    empireId: string,
    onProgress?: (loaded: number, total: number) => void
  ): Promise<void> {
    const empire = this.getEmpireInfo(empireId)
    if (!empire) throw new Error(`Unknown empire: ${empireId}`)

    const cache = await caches.open(CACHE_NAME)
    let loadedBytes = 0

    const years = await this.getAvailableYears(empireId, cache)
    const total = years.length * 10 * 1024 // Rough estimate

    // Every empire uses the same cities and region labels.
    for (const url of SHARED_FILES) {
      if (!(await cache.match(url))?.ok) await cache.put(url, await fetchFile(url))
    }

    for (const year of years) {
      const url = yearUrl(empireId, year)
      const fileResponse = await fetchFile(url)
      const blob = await fileResponse.clone().blob()
      loadedBytes += blob.size
      await cache.put(url, fileResponse)
      onProgress?.(Math.min(loadedBytes, total), total)
    }

    await OfflineStorage.addDownloadedEmpire(empireId)
  }

  /**
   * Check if an empire is cached
   */
  async isEmpireCached(empireId: string): Promise<boolean> {
    return (await this.getCachedEmpires()).includes(empireId)
  }

  /**
   * An older download may have marked an empire despite missing files.
   * Read only the metadata bodies, compare the boundaries by exact URL.
   */
  async getCachedEmpires(state?: DownloadState): Promise<string[]> {
    const { empires } = state ?? await OfflineStorage.getDownloadState()
    if (!empires?.length) return []
    const cache = await caches.open(CACHE_NAME)
    const paths = new Set((await cache.keys()).map(request => {
      const { pathname, search } = new URL(request.url)
      return pathname + search
    }))
    if (!SHARED_FILES.every(url => paths.has(url))) return []
    const complete = await Promise.all(empires.map(async id => {
      const response = await cache.match(metadataUrl(id))
      if (!response?.ok) return false
      try {
        const metadata = await response.json()
        return hasBoundaryYears(metadata) && metadata.years.every(year => paths.has(yearUrl(id, year)))
      } catch (error) {
        // A corrupt manifest can be downloaded again. Storage errors still surface.
        if (error instanceof SyntaxError) return false
        throw error
      }
    }))
    return empires.filter((_, index) => complete[index])
  }

  /**
   * Remove cached empire data
   */
  async clearEmpire(empireId: string): Promise<void> {
    const cache = await caches.open(CACHE_NAME)
    const prefix = `${HISTORICAL_BASE_PATH}/${empireId}/`
    for (const request of await cache.keys()) {
      if (new URL(request.url).pathname.startsWith(prefix)) await cache.delete(request)
    }

    await OfflineStorage.removeDownloadedEmpire(empireId)
  }

  /**
   * Clear all cached empire data
   */
  async clearAllEmpires(): Promise<void> {
    // DownloadManager clears the stored selection first. The cache also
    // contains partial downloads, which never received a completion mark.
    await caches.delete(CACHE_NAME)
    const state = await OfflineStorage.getDownloadState()
    state.empires = []
    await OfflineStorage.setMetadata('download-state', state)
  }

  /**
   * Estimate size for an empire download (rough estimate: ~10KB per year file)
   */
  estimateEmpireSize(_empireId: string): number {
    return 100 * 1024 // 100KB rough estimate per empire
  }

  /**
   * Estimate total size for multiple empires
   */
  estimateSize(empireIds: string[]): number {
    return empireIds.reduce((total, id) => total + this.estimateEmpireSize(id), 0)
  }

  /**
   * Get total size of all empires (rough estimate)
   */
  getTotalSize(): number {
    return this.estimateSize(EMPIRES.map(empire => empire.id))
  }
}

export const EmpireCache = new EmpireCacheClass()
