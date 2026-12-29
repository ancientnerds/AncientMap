/**
 * DownloadManager - Modal UI for managing offline data downloads
 * Uses service layer for all download operations (no inline logic)
 */

import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { OfflineStorage, DownloadState } from '../services/OfflineStorage'
import { fetchSourceSites } from '../services/sourcePages'
import { BasemapCache, BasemapType } from '../services/BasemapCache'
import { VectorLayerCache } from '../services/VectorLayerCache'
import { EmpireCache } from '../services/EmpireCache'
import { downloadGlobeStart, missingGlobeStartFiles, startFilesSize, type StartFile } from '../services/GlobeStartCache'
import { DEFAULT_SOURCE } from '../data/DataStore'
import { reportAchievementEvent } from '../utils/cardApi'
import { ImageCache } from '../services/ImageCache'
import './DownloadManager.css'

interface DownloadManagerProps {
  isOpen: boolean
  onClose: () => void
  sources: Array<{
    id: string
    name: string
    count: number
    color: string
  }>
  isOffline: boolean
  onToggleOffline: () => void
  /**
   * Resolves once the service worker that serves the page offline is active
   * (pwa/registerServiceWorker.ts ensureServiceWorkerActive); rejects with why
   * it cannot be. null where no worker exists (dev builds have no /sw.js).
   */
  ensureOfflineWorker: (() => Promise<void>) | null
}

interface DownloadProgress {
  type: 'source' | 'basemap' | 'layer' | 'empire'
  id: string
  loaded: number
  total: number
  label: string
}

/**
 * Format bytes to human readable string
 * Supports B, KB, MB, GB, TB
 */
function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B'
  if (bytes < 0) return '0 B'

  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(k)), sizes.length - 1)
  const value = bytes / Math.pow(k, i)

  // Show more precision for larger units
  if (i >= 3) { // GB or TB
    return value.toFixed(2) + ' ' + sizes[i]
  } else if (i >= 2) { // MB
    return value.toFixed(1) + ' ' + sizes[i]
  } else {
    return Math.round(value) + ' ' + sizes[i]
  }
}

// The default source's full payload (downloadSource: /sites/all without `fields`), measured
// on production 2026-09-23: 5,004 sites, 10,067,793 B raw (what IndexedDB stores), 3,137,180 B
// gzip on the wire. Every download stores it, so its estimate uses this and not the guess.
const DEFAULT_SOURCE_BYTES_PER_SITE = 2_012

/** Size of a source's offline records: measured for the default source, a rough 50 bytes per site for the others. */
function sourceSize(sourceId: string, count: number): number {
  return count * (sourceId === DEFAULT_SOURCE ? DEFAULT_SOURCE_BYTES_PER_SITE : 50)
}

/** Store one complete source in IndexedDB, never just the first pages. */
async function downloadSource(sourceId: string): Promise<number> {
  const sites = await fetchSourceSites(sourceId, site => site, {
    request: fetch, errorPrefix: `Failed to download source ${sourceId}: `,
  })
  await OfflineStorage.saveSites(sourceId, sites)
  return sites.length
}

async function readDownloadState(): Promise<DownloadState> {
  const state = await OfflineStorage.getDownloadState()
  if (!state.empires.length) return state
  return { ...state, empires: await EmpireCache.getCachedEmpires(state) }
}

/** Some offline download was made (the legacy basemap quality included). */
function hasOfflineDownload(state: DownloadState): boolean {
  return Object.keys(state.sources).length > 0 || state.empires.length > 0
    || (state.layers ?? []).length > 0 || (state.basemapItems ?? []).length > 0
    || state.basemapQuality !== 'none'
}

export default function DownloadManager({ isOpen, onClose, sources, isOffline, onToggleOffline, ensureOfflineWorker }: DownloadManagerProps) {
  // State
  const [downloadState, setDownloadState] = useState<DownloadState | null>(null)
  const [selectedSources, setSelectedSources] = useState<Set<string>>(new Set())
  const [selectedBasemaps, setSelectedBasemaps] = useState<Set<BasemapType>>(new Set())
  // Basemap items whose download is complete (every file cached), not just marked downloaded
  const [downloadedBasemaps, setDownloadedBasemaps] = useState<Set<BasemapType>>(new Set())
  // The files the globe's start cannot do without offline that it would not find;
  // every download stores them, and the default source with them (its sites: the
  // offline start reads IndexedDB only when a source is stored). null until checked:
  // nothing is offered for them before the check has answered.
  const [globeStartMissing, setGlobeStartMissing] = useState<StartFile[] | null>(null)
  const [selectedLayers, setSelectedLayers] = useState<Set<string>>(new Set())
  // Layers whose download is complete (every file cached), not just marked downloaded
  const [downloadedLayers, setDownloadedLayers] = useState<Set<string>>(new Set())
  const [selectedEmpires, setSelectedEmpires] = useState<Set<string>>(new Set())
  const [progress, setProgress] = useState<DownloadProgress | null>(null)
  const [downloadSpeed, setDownloadSpeed] = useState(0) // bytes per second
  const speedTrackingRef = useRef<{ lastTime: number; lastBytes: number }>({ lastTime: 0, lastBytes: 0 })
  const [operation, setOperation] = useState<'idle' | 'download' | 'clear' | { images: string }>('idle')
  const busy = operation !== 'idle'
  const [storageUsed, setStorageUsed] = useState(0)
  const [activeTab, setActiveTab] = useState<'sources' | 'layers' | 'basemap' | 'empires'>('layers')
  const [showClearConfirm, setShowClearConfirm] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  // Image pre-download state
  const downloadingImagesSourceId = typeof operation === 'object' ? operation.images : null
  const [imageDownloadProgress, setImageDownloadProgress] = useState<{ loaded: number; total: number } | null>(null)

  // Get data from services
  const vectorLayers = useMemo(() => VectorLayerCache.getAvailableLayers(), [])
  const basemapItems = useMemo(() => BasemapCache.getBasemapItems(), [])
  const empiresByRegion = useMemo(() => EmpireCache.getEmpiresByRegion(), [])
  const allEmpires = useMemo(() => EmpireCache.getAvailableEmpires(), [])

  // Load current download state
  useEffect(() => {
    if (!isOpen) return

    setDownloadError(null)
    const loadState = async () => {
      const state = await readDownloadState()
      setDownloadState(state)

      // Pre-select already cached items
      setSelectedSources(new Set(Object.keys(state.sources)))
      const basemaps = await BasemapCache.getCachedItems(state)
      setDownloadedBasemaps(new Set(basemaps))
      setSelectedBasemaps(new Set(basemaps))
      setGlobeStartMissing(await missingGlobeStartFiles())
      const layers = await VectorLayerCache.getCachedLayers(state)
      setDownloadedLayers(new Set(layers))
      setSelectedLayers(new Set(layers))
      setSelectedEmpires(new Set(state.empires))

      // Get storage estimate
      const estimate = await OfflineStorage.getStorageEstimate()
      setStorageUsed(estimate.used)
    }

    loadState().catch(error => setDownloadError(`Could not read offline data. ${error}`))
  }, [isOpen])

  // Toggle handlers - don't allow unchecking cached items
  const toggleSource = useCallback((id: string) => {
    // Don't allow unchecking cached items
    if (downloadState?.sources[id]?.cached) return
    setSelectedSources(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }, [downloadState])

  const toggleBasemap = useCallback((id: BasemapType) => {
    // Don't allow unchecking cached items
    if (downloadedBasemaps.has(id)) return
    setSelectedBasemaps(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }, [downloadedBasemaps])

  const toggleLayer = useCallback((id: string) => {
    // Don't allow unchecking cached items
    if (downloadedLayers.has(id)) return
    setSelectedLayers(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }, [downloadedLayers])

  const toggleEmpire = useCallback((id: string) => {
    // Don't allow unchecking cached items
    if (downloadState?.empires.includes(id)) return
    setSelectedEmpires(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }, [downloadState])

  // Select all handlers
  const selectAllSources = useCallback(() => {
    const allIds = sources.map(s => s.id)
    setSelectedSources(prev =>
      allIds.every(id => prev.has(id)) ? new Set() : new Set(allIds)
    )
  }, [sources])

  const selectAllBasemaps = useCallback(() => {
    const allIds = basemapItems.map(item => item.id)
    setSelectedBasemaps(prev =>
      allIds.every(id => prev.has(id)) ? new Set() : new Set(allIds)
    )
  }, [basemapItems])

  const selectAllLayers = useCallback(() => {
    const allIds = vectorLayers.map(l => l.id)
    setSelectedLayers(prev =>
      allIds.every(id => prev.has(id)) ? new Set() : new Set(allIds)
    )
  }, [vectorLayers])

  const selectAllEmpires = useCallback(() => {
    const allIds = allEmpires.map(e => e.id)
    setSelectedEmpires(prev =>
      allIds.every(id => prev.has(id)) ? new Set() : new Set(allIds)
    )
  }, [allEmpires])

  // Calculate estimated download size; startOnlyLabel: nothing ticked is new, but an
  // earlier download lacks the globe's start files or the default source (made
  // before every download stored them), and the footer names what it lacks
  const { estimatedSize, startOnlyLabel } = useMemo(() => {
    let size = 0

    // Sources; the default source comes with the start files (below)
    for (const sourceId of selectedSources) {
      if (sourceId === DEFAULT_SOURCE || downloadState?.sources[sourceId]?.cached) continue
      const source = sources.find(s => s.id === sourceId)
      if (source) size += sourceSize(source.id, source.count)
    }

    // Basemaps
    const newBasemaps = [...selectedBasemaps].filter(
      id => !downloadedBasemaps.has(id)
    )
    size += BasemapCache.estimateSize(newBasemaps)

    // Vector layers
    const newLayers = [...selectedLayers].filter(
      id => !downloadedLayers.has(id)
    )
    size += VectorLayerCache.estimateSize(newLayers)

    // Empires
    for (const empireId of selectedEmpires) {
      if (downloadState?.empires.includes(empireId)) continue
      size += EmpireCache.estimateEmpireSize(empireId)
    }

    // Any download brings the globe's start files and the default source along
    // (handleDownload), and an earlier download without them is offered them on their own
    const startSourceMissing = downloadState !== null && !downloadState.sources[DEFAULT_SOURCE]?.cached
    const ticked = size > 0 || (startSourceMissing && selectedSources.has(DEFAULT_SOURCE))
    const hasDownload = downloadState !== null && hasOfflineDownload(downloadState)
    const startNeeded = globeStartMissing !== null && (globeStartMissing.length > 0 || startSourceMissing) && (ticked || hasDownload)
    const startSource = sources.find(s => s.id === DEFAULT_SOURCE)
    const startSize = !startNeeded ? 0
      : startFilesSize(globeStartMissing) + (startSourceMissing && startSource ? sourceSize(startSource.id, startSource.count) : 0)
    const startFilesMissing = globeStartMissing !== null && globeStartMissing.length > 0
    const missingParts = startFilesMissing && startSourceMissing ? 'Globe start files and default sites'
      : startFilesMissing ? 'Globe start files' : 'Default sites'
    return {
      estimatedSize: size + startSize,
      startOnlyLabel: startNeeded && !ticked ? `${missingParts} missing: ` : '',
    }
  }, [selectedSources, selectedBasemaps, selectedLayers, selectedEmpires, downloadState, downloadedLayers, downloadedBasemaps, globeStartMissing, sources])

  // Update progress with speed calculation
  const updateProgressWithSpeed = useCallback((loaded: number, total: number) => {
    const now = Date.now()
    const { lastTime, lastBytes } = speedTrackingRef.current

    if (lastTime > 0 && now - lastTime > 100) { // Update speed every 100ms minimum
      const timeDelta = (now - lastTime) / 1000 // seconds
      const bytesDelta = loaded - lastBytes
      if (timeDelta > 0 && bytesDelta > 0) {
        setDownloadSpeed(bytesDelta / timeDelta)
      }
    }

    speedTrackingRef.current = { lastTime: now, lastBytes: loaded }
    setProgress(prev => prev ? { ...prev, loaded, total } : null)
  }, [])

  // Reset speed tracking when starting a new download item
  const resetSpeedTracking = useCallback(() => {
    speedTrackingRef.current = { lastTime: Date.now(), lastBytes: 0 }
    setDownloadSpeed(0)
  }, [])

  // Download handlers using services
  const downloadSources = async (failures: string[]) => {
    const toDownload = [...selectedSources].filter(
      // The default source came with the start files (downloadGlobeStartFiles)
      id => id !== DEFAULT_SOURCE && !downloadState?.sources[id]?.cached
    )

    for (const sourceId of toDownload) {
      const source = sources.find(s => s.id === sourceId)
      if (!source) continue

      setProgress({
        type: 'source',
        id: sourceId,
        loaded: 0,
        total: source.count,
        label: source.name
      })

      try {
        const count = await downloadSource(sourceId)
        setProgress(prev => prev ? { ...prev, loaded: count } : null)
      } catch (error) {
        failures.push(`${source.name}: ${error}`)
      }
    }
  }

  /**
   * What the globe's start cannot do without offline: the start files and the
   * default source's sites (DataStore starts offline from IndexedDB only when a
   * source is stored). A failure stops the whole download.
   */
  const downloadGlobeStartFiles = async () => {
    const missing = await missingGlobeStartFiles()
    if (missing.length > 0) {
      setProgress({ type: 'basemap', id: 'globe-start', loaded: 0, total: startFilesSize(missing), label: 'Globe start files' })
      resetSpeedTracking()
      await downloadGlobeStart(missing, (loaded, total) => updateProgressWithSpeed(loaded, total))
    }
    const state = await OfflineStorage.getDownloadState()
    if (state.sources[DEFAULT_SOURCE]?.cached) return
    const source = sources.find(s => s.id === DEFAULT_SOURCE)
    setProgress({ type: 'source', id: DEFAULT_SOURCE, loaded: 0, total: source?.count ?? 0, label: source?.name ?? DEFAULT_SOURCE })
    const count = await downloadSource(DEFAULT_SOURCE)
    setProgress(prev => prev ? { ...prev, loaded: count, total: count } : null)
  }

  const downloadBasemaps = async (failures: string[]) => {
    const toDownload = [...selectedBasemaps].filter(
      id => !downloadedBasemaps.has(id)
    )

    for (const itemId of toDownload) {
      const info = BasemapCache.getBasemapItemInfo(itemId)
      setProgress({
        type: 'basemap',
        id: itemId,
        loaded: 0,
        total: info.totalSize,
        label: info.name
      })
      resetSpeedTracking()

      try {
        await BasemapCache.downloadBasemapItem(itemId, (loaded, total) => {
          updateProgressWithSpeed(loaded, total)
        })
      } catch (error) {
        failures.push(`${info.name}: ${error}`)
      }
    }
  }

  const downloadLayers = async (failures: string[]) => {
    const toDownload = [...selectedLayers].filter(
      id => !downloadedLayers.has(id)
    )

    for (const layerId of toDownload) {
      const layer = VectorLayerCache.getLayerInfo(layerId)
      if (!layer) continue

      setProgress({
        type: 'layer',
        id: layerId,
        loaded: 0,
        total: layer.estimatedSize,
        label: layer.name
      })
      resetSpeedTracking()

      try {
        await VectorLayerCache.downloadLayer(layerId, (loaded, total) => {
          updateProgressWithSpeed(loaded, total)
        })
      } catch (error) {
        failures.push(`${layer.name}: ${error}`)
      }
    }
  }

  const downloadEmpires = async (failures: string[]) => {
    const toDownload = [...selectedEmpires].filter(
      id => !downloadState?.empires.includes(id)
    )

    for (const empireId of toDownload) {
      const empire = EmpireCache.getEmpireInfo(empireId)
      if (!empire) continue

      setProgress({
        type: 'empire',
        id: empireId,
        loaded: 0,
        total: EmpireCache.estimateEmpireSize(empireId),
        label: empire.name
      })
      resetSpeedTracking()

      try {
        await EmpireCache.downloadEmpire(empireId, (loaded, total) => {
          updateProgressWithSpeed(loaded, total)
        })
      } catch (error) {
        failures.push(`${empire.name}: ${error}`)
      }
    }
  }

  const handleDownload = async () => {
    setOperation('download')
    setDownloadError(null)

    try {
      // Without the worker's precache the next offline visit does not load at all
      if (ensureOfflineWorker) {
        try {
          await ensureOfflineWorker()
        } catch (error) {
          console.error('[DownloadManager] service worker:', error)
          setDownloadError(`Offline use is not possible in this browser: ${error instanceof Error ? error.message : String(error)}`)
          return
        }
      }
      await downloadGlobeStartFiles()
      // Independent items still download after a failure. Keep the failed
      // items selected so a retry only needs to fetch what is missing.
      const failures: string[] = []
      await downloadSources(failures)
      await downloadLayers(failures)
      await downloadBasemaps(failures)
      await downloadEmpires(failures)

      // Refresh state
      const state = await readDownloadState()
      setDownloadState(state)
      setDownloadedLayers(new Set(await VectorLayerCache.getCachedLayers(state)))
      setDownloadedBasemaps(new Set(await BasemapCache.getCachedItems(state)))
      setGlobeStartMissing(await missingGlobeStartFiles())

      const estimate = await OfflineStorage.getStorageEstimate()
      setStorageUsed(estimate.used)

      if (failures.length) setDownloadError(`Download incomplete. ${failures.join(' · ')}`)
      else reportAchievementEvent('offline_downloaded')
    } catch (error) {
      console.error('Download error:', error)
      setDownloadError(`Download failed. ${error}`)
    } finally {
      setOperation('idle')
      setProgress(null)
    }
  }

  const handleClearAll = async () => {
    setShowClearConfirm(false)
    setDownloadError(null)
    setOperation('clear')
    try {
      await clearOfflineData()
    } catch (error) {
      setDownloadError(`Could not clear offline data. ${error}`)
    } finally {
      setOperation('idle')
    }
  }

  const clearOfflineData = async () => {
    await OfflineStorage.clearAllSites()
    await ImageCache.clear()
    await BasemapCache.clearAll()
    await VectorLayerCache.clearAllLayers()
    await EmpireCache.clearAllEmpires()

    setSelectedSources(new Set())
    setSelectedBasemaps(new Set())
    setSelectedLayers(new Set())
    setSelectedEmpires(new Set())

    const state = await OfflineStorage.getDownloadState()
    setDownloadState(state)
    setDownloadedLayers(new Set())
    setDownloadedBasemaps(new Set())
    setGlobeStartMissing(await missingGlobeStartFiles())

    const estimate = await OfflineStorage.getStorageEstimate()
    setStorageUsed(estimate.used)
  }

  // Download images for a cached source
  const downloadImagesForSource = async (sourceId: string) => {
    if (busy) return

    setOperation({ images: sourceId })
    setDownloadError(null)
    setImageDownloadProgress({ loaded: 0, total: 0 })

    try {
      // Get all image URLs for this source
      const imageUrls = await OfflineStorage.getImageUrlsForSource(sourceId)
      if (imageUrls.length === 0) return

      setImageDownloadProgress({ loaded: 0, total: imageUrls.length })

      // Bulk cache images with progress
      const stored = await ImageCache.bulkCache(imageUrls, (loaded, total) => {
        setImageDownloadProgress({ loaded, total })
      })
      if (stored < imageUrls.length) {
        setDownloadError(`Could not store ${imageUrls.length - stored} of ${imageUrls.length} images for ${sourceId}.`)
      }
    } catch (error) {
      setDownloadError(`Could not download images for ${sourceId}. ${error}`)
    } finally {
      setOperation('idle')
      setImageDownloadProgress(null)
    }
  }

  if (!isOpen) return null

  // Render helpers
  const renderCheckbox = (isSelected: boolean) => (
    <span className={`dm-checkbox ${isSelected ? 'checked' : ''}`}>
      {isSelected && (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
          <polyline points="20 6 9 17 4 12"/>
        </svg>
      )}
    </span>
  )

  return (
    <div className="download-manager-overlay" onClick={onClose}>
      <div className="download-manager-modal" onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="dm-header">
          <div className="dm-header-content">
            <h2>Offline Data Manager</h2>
            <p className="dm-explainer">Download site data, basemaps, and historical empires for offline field use.</p>
          </div>
          <button className="dm-close-btn" onClick={onClose}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6L6 18M6 6l12 12"/>
            </svg>
          </button>
        </div>

        {/* Offline Mode Toggle */}
        <div className="dm-mode-toggle">
          <div className="dm-mode-status">
            <span className={`dm-mode-led ${isOffline ? 'offline' : 'online'}`} />
            <span className="dm-mode-label">
              {isOffline ? 'Offline Mode Active' : 'Online Mode Active'}
            </span>
          </div>
          <button
            className={`dm-mode-btn ${isOffline ? 'go-online' : 'go-offline'}`}
            onClick={onToggleOffline}
          >
            {isOffline ? 'Go Online' : 'Go Offline'}
          </button>
        </div>

        {/* Storage info */}
        <div className="dm-storage-info">
          {(() => {
            // Calculate total as: used + selected (what will be stored after download)
            const totalAfterDownload = storageUsed + estimatedSize
            const barMax = Math.max(totalAfterDownload, storageUsed, 1) // Avoid division by zero
            const usedPercent = (storageUsed / barMax) * 100
            const selectedPercent = (estimatedSize / barMax) * 100

            return (
              <>
                <div className="storage-bar">
                  <div
                    className="storage-used"
                    style={{ width: `${usedPercent}%` }}
                  />
                  {estimatedSize > 0 && (
                    <div
                      className="storage-preview"
                      style={{
                        left: `${usedPercent}%`,
                        width: `${selectedPercent}%`
                      }}
                    />
                  )}
                </div>
                <div className="storage-text">
                  <span>{formatBytes(storageUsed)} used</span>
                  {estimatedSize > 0 && (
                    <span className="storage-preview-text"> + {formatBytes(estimatedSize)} selected</span>
                  )}
                  <span className="storage-total"> = {formatBytes(totalAfterDownload)} total</span>
                </div>
              </>
            )
          })()}
        </div>

        {/* Tabs */}
        <div className="dm-tabs">
          {(['layers', 'basemap', 'empires', 'sources'] as const).map(tab => (
            <button
              key={tab}
              className={`dm-tab ${activeTab === tab ? 'active' : ''}`}
              onClick={() => setActiveTab(tab)}
            >
              {tab === 'sources' ? `Sources (${sources.length})` :
               tab === 'layers' ? `Layers (${vectorLayers.length})` :
               tab === 'empires' ? `Empires (${allEmpires.length})` :
               'Basemap'}
            </button>
          ))}
        </div>

        {/* Content */}
        <div className="dm-content">
          {/* Sources Tab */}
          {activeTab === 'sources' && (
            <div className="dm-section">
              <div className="dm-section-header">
                <span className="dm-section-title">Archaeological Site Sources</span>
                <button className="dm-select-all-btn" onClick={selectAllSources} disabled={busy}>
                  {sources.every(s => selectedSources.has(s.id)) ? 'Deselect All' : 'Select All'}
                </button>
              </div>
              <div className="dm-list">
                {sources.map(source => (
                  <div
                    key={source.id}
                    className={`dm-item ${selectedSources.has(source.id) ? 'selected' : ''} ${busy ? 'disabled' : ''}`}
                    onClick={() => !busy && toggleSource(source.id)}
                  >
                    {renderCheckbox(selectedSources.has(source.id))}
                    <span className="item-color" style={{ backgroundColor: source.color }} />
                    <span className="item-name">{source.name}</span>
                    {downloadState?.sources[source.id]?.cached && <span className="cached-badge">Cached</span>}
                    {/* Download Images button for cached sources */}
                    {downloadState?.sources[source.id]?.cached && (
                      <button
                        className="dm-download-images-btn"
                        onClick={(e) => {
                          e.stopPropagation()
                          downloadImagesForSource(source.id)
                        }}
                        disabled={busy}
                      >
                        {downloadingImagesSourceId === source.id && imageDownloadProgress
                          ? `${imageDownloadProgress.loaded}/${imageDownloadProgress.total}`
                          : 'Images'
                        }
                      </button>
                    )}
                    <span className="item-meta">
                      {source.count.toLocaleString()} sites (~{formatBytes(sourceSize(source.id, source.count))})
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Layers Tab */}
          {activeTab === 'layers' && (
            <div className="dm-section">
              <div className="dm-section-header">
                <span className="dm-section-title">Vector Layers</span>
                <button className="dm-select-all-btn" onClick={selectAllLayers} disabled={busy}>
                  {vectorLayers.every(l => selectedLayers.has(l.id)) ? 'Deselect All' : 'Select All'}
                </button>
              </div>
              <p className="dm-section-note">Includes coastlines, borders, rivers, lakes, and paleoshorelines at multiple LODs.</p>
              <div className="dm-list">
                {vectorLayers.map(layer => (
                  <div
                    key={layer.id}
                    className={`dm-item ${selectedLayers.has(layer.id) ? 'selected' : ''} ${busy ? 'disabled' : ''}`}
                    onClick={() => !busy && toggleLayer(layer.id)}
                  >
                    {renderCheckbox(selectedLayers.has(layer.id))}
                    <span className="item-color" style={{ backgroundColor: layer.color }} />
                    <span className="item-name">{layer.name}</span>
                    {downloadedLayers.has(layer.id) && <span className="cached-badge">Cached</span>}
                    <span className="item-meta">
                      {layer.fileCount} files ({formatBytes(layer.estimatedSize)})
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Basemap Tab */}
          {activeTab === 'basemap' && (
            <div className="dm-section">
              <div className="dm-section-header">
                <span className="dm-section-title">Basemap Data</span>
                <button className="dm-select-all-btn" onClick={selectAllBasemaps} disabled={busy}>
                  {basemapItems.every(item => selectedBasemaps.has(item.id)) ? 'Deselect All' : 'Select All'}
                </button>
              </div>
              <p className="dm-section-note">Download satellite imagery for offline use. Geographic labels come with every download.</p>
              <div className="dm-list">
                {basemapItems.map(item => (
                  <div
                    key={item.id}
                    className={`dm-item ${selectedBasemaps.has(item.id) ? 'selected' : ''} ${busy ? 'disabled' : ''}`}
                    onClick={() => !busy && toggleBasemap(item.id)}
                  >
                    {renderCheckbox(selectedBasemaps.has(item.id))}
                    <span className="item-name">{item.name}</span>
                    {downloadedBasemaps.has(item.id) && <span className="cached-badge">Cached</span>}
                    <span className="item-meta">
                      {item.files.length} file{item.files.length > 1 ? 's' : ''} ({formatBytes(item.totalSize)})
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Empires Tab */}
          {activeTab === 'empires' && (
            <div className="dm-section">
              <div className="dm-section-header">
                <span className="dm-section-title">Historical Empire Boundaries</span>
                <button className="dm-select-all-btn" onClick={selectAllEmpires} disabled={busy}>
                  {allEmpires.every(e => selectedEmpires.has(e.id)) ? 'Deselect All' : 'Select All'}
                </button>
              </div>
              <p className="dm-section-note">Total: {formatBytes(EmpireCache.getTotalSize())} for all {allEmpires.length} empires</p>
              <div className="dm-list">
                {Object.entries(empiresByRegion).map(([region, empires]) => (
                  <div key={region} className="dm-empire-region">
                    <div className="dm-region-title">{region}</div>
                    {empires.map(empire => (
                      <div
                        key={empire.id}
                        className={`dm-item ${selectedEmpires.has(empire.id) ? 'selected' : ''} ${busy ? 'disabled' : ''}`}
                        onClick={() => !busy && toggleEmpire(empire.id)}
                      >
                        {renderCheckbox(selectedEmpires.has(empire.id))}
                        <span className="item-color" style={{ backgroundColor: `#${empire.color.toString(16).padStart(6, '0')}` }} />
                        <span className="item-name">{empire.name}</span>
                        {downloadState?.empires.includes(empire.id) && <span className="cached-badge">Cached</span>}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Progress bar */}
        {progress && (
          <div className="dm-progress">
            <div className="progress-label">Downloading: {progress.label}</div>
            <div className="progress-bar">
              <div
                className="progress-fill"
                style={{ width: `${(progress.loaded / progress.total) * 100}%` }}
              />
            </div>
            <div className="progress-text">
              {progress.type === 'source'
                ? `${progress.loaded.toLocaleString()} / ${progress.total.toLocaleString()} sites`
                : `${formatBytes(progress.loaded)} / ${formatBytes(progress.total)}${downloadSpeed > 0 ? ` - ${formatBytes(downloadSpeed)}/s` : ''}`}
            </div>
          </div>
        )}

        {/* Footer */}
        <div className="dm-footer">
          <div className="dm-status">
            {downloadError ? (
              <span className="empty-status" role="alert">{downloadError}</span>
            ) : operation === 'download' && progress ? (
              <span className="download-status">
                {progress.type === 'source'
                  ? `${progress.loaded.toLocaleString()} / ${progress.total.toLocaleString()} sites`
                  : `${formatBytes(progress.loaded)} / ${formatBytes(progress.total)}${downloadSpeed > 0 ? ` - ${formatBytes(downloadSpeed)}/s` : ''}`}
              </span>
            ) : estimatedSize > 0 ? (
              <span className="ready-status">{startOnlyLabel}{formatBytes(estimatedSize)} ready to download</span>
            ) : (
              <span className="empty-status">Select items to download</span>
            )}
          </div>
          <div className="dm-actions">
            <button className="dm-clear-btn" onClick={() => setShowClearConfirm(true)} disabled={busy}>
              Clear All
            </button>
            <button
              className="dm-download-btn"
              onClick={handleDownload}
              disabled={busy || estimatedSize === 0}
            >
              {operation === 'download' ? 'Downloading...' : 'Download Offline Data'}
            </button>
          </div>
        </div>

        {/* Clear Confirmation Dialog */}
        {showClearConfirm && (
          <div className="dm-confirm-overlay" onClick={() => setShowClearConfirm(false)}>
            <div className="dm-confirm-dialog" onClick={e => e.stopPropagation()}>
              <div className="dm-confirm-icon">
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                  <path d="M12 9v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/>
                </svg>
              </div>
              <h3>Clear All Offline Data?</h3>
              <p>This will remove all cached sites, images, basemaps, layers, and empire data. You will need to re-download for offline use.</p>
              <div className="dm-confirm-actions">
                <button className="dm-confirm-cancel" onClick={() => setShowClearConfirm(false)}>
                  Cancel
                </button>
                <button className="dm-confirm-delete" onClick={handleClearAll}>
                  Clear All Data
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
