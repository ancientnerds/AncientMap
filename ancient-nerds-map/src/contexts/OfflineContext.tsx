/**
 * OfflineContext - React Context for offline mode state
 *
 * Provides offline state to all React components via useOffline() hook.
 * Syncs with the OfflineFetch singleton service.
 * Tracks what data is cached for offline availability indicators.
 */

import { createContext, useContext, useState, useEffect, useCallback, ReactNode } from 'react'
import { OfflineFetch } from '../services/OfflineFetch'
import { OfflineStorage, type QueuedContribution } from '../services/OfflineStorage'
import { VectorLayerCache } from '../services/VectorLayerCache'
import { BasemapCache } from '../services/BasemapCache'
import { EmpireCache } from '../services/EmpireCache'

interface OfflineContextValue {
  isOffline: boolean
  setOfflineMode: (offline: boolean) => void
  pendingContributions: number
  contributionDrafts: QueuedContribution[]
  refreshContributions: () => Promise<void>
  // Cache state for offline availability indicators
  cachedSourceIds: Set<string>
  cachedEmpireIds: Set<string>
  cachedLayerIds: Set<string>
  cachedBasemapQualities: Set<string>
  cachedBasemapItems: Set<string>  // BasemapType: 'satellite'
  hasMapboxTilesCached: boolean    // Derived: whether satellite basemap is downloaded
  refreshCacheState: () => Promise<void>
}

const OfflineContext = createContext<OfflineContextValue | null>(null)

interface OfflineProviderProps {
  children: ReactNode
}

// Empty sets for initial state
const EMPTY_SET = new Set<string>()

/**
 * Provider component that wraps the app
 * Syncs React state with OfflineFetch service
 */
export function OfflineProvider({ children }: OfflineProviderProps) {
  const [isOffline, setIsOffline] = useState(OfflineFetch.isOffline)
  const [contributionDrafts, setContributionDrafts] = useState<QueuedContribution[]>([])

  // Cache state - what's been downloaded
  const [cachedSourceIds, setCachedSourceIds] = useState<Set<string>>(EMPTY_SET)
  const [cachedEmpireIds, setCachedEmpireIds] = useState<Set<string>>(EMPTY_SET)
  const [cachedLayerIds, setCachedLayerIds] = useState<Set<string>>(EMPTY_SET)
  const [cachedBasemapQualities, setCachedBasemapQualities] = useState<Set<string>>(EMPTY_SET)
  const [cachedBasemapItems, setCachedBasemapItems] = useState<Set<string>>(EMPTY_SET)

  // Derived: whether Mapbox tiles (satellite basemap) are cached for offline use
  const hasMapboxTilesCached = cachedBasemapItems.has('satellite')

  // Function to refresh cache state from OfflineStorage. Every 5 s for the whole
  // session, and App and Globe consume it: one read of the download state, and
  // every setter after the last await, so React commits once per tick.
  const refreshCacheState = useCallback(async () => {
    try {
      const state = await OfflineStorage.getDownloadState()
      // Older download records can outlive the cached files.
      const [basemapItems, layerIds, empireIds] = await Promise.all([
        BasemapCache.getCachedItems(state),
        VectorLayerCache.getCachedLayers(state),
        EmpireCache.getCachedEmpires(state),
      ])

      // Extract cached source IDs
      const sourceIds = new Set<string>(
        Object.entries(state.sources)
          .filter(([_, info]) => info.cached)
          .map(([id]) => id)
      )
      setCachedSourceIds(sourceIds)

      setCachedEmpireIds(new Set(empireIds))

      // Extract cached basemap qualities
      setCachedBasemapQualities(new Set(state.basemapQualities || []))

      setCachedBasemapItems(new Set(basemapItems))
      setCachedLayerIds(new Set(layerIds))
    } catch (e) {
      // OfflineStorage not available - leave empty sets
    }
  }, [])

  // Sync with OfflineFetch service
  useEffect(() => {
    const unsubscribe = OfflineFetch.onOfflineModeChange((offline) => {
      setIsOffline(offline)
    })
    return unsubscribe
  }, [])

  // Load cache state on mount and refresh periodically
  useEffect(() => {
    // Initial load
    refreshCacheState()

    // Refresh every 5 seconds to catch newly downloaded data
    const interval = setInterval(refreshCacheState, 5000)
    return () => clearInterval(interval)
  }, [refreshCacheState])

  // Also refresh cache state when offline mode changes
  useEffect(() => {
    refreshCacheState()
  }, [isOffline, refreshCacheState])

  const refreshContributions = useCallback(async () => {
    try {
      const drafts = await OfflineStorage.getPendingContributions()
      // Avoid re-rendering the globe on every poll when the queue is unchanged.
      setContributionDrafts(previous =>
        previous.length === drafts.length && previous.every((draft, i) =>
          draft.id === drafts[i].id && draft.revision === drafts[i].revision
        ) ? previous : drafts
      )
    } catch {
      // Keep the last known list if IndexedDB becomes unavailable.
    }
  }, [])

  // Other tabs may also have saved or submitted drafts.
  useEffect(() => {
    void refreshContributions()
    const interval = setInterval(refreshContributions, 5000)
    return () => clearInterval(interval)
  }, [refreshContributions])

  // Handler that updates both service and React state
  const handleSetOfflineMode = (offline: boolean) => {
    OfflineFetch.setOfflineMode(offline)
    setIsOffline(offline)
  }

  return (
    <OfflineContext.Provider
      value={{
        isOffline,
        setOfflineMode: handleSetOfflineMode,
        pendingContributions: contributionDrafts.length,
        contributionDrafts,
        refreshContributions,
        cachedSourceIds,
        cachedEmpireIds,
        cachedLayerIds,
        cachedBasemapQualities,
        cachedBasemapItems,
        hasMapboxTilesCached,
        refreshCacheState,
      }}
    >
      {children}
    </OfflineContext.Provider>
  )
}

/**
 * Hook to access offline state from any component
 */
export function useOffline(): OfflineContextValue {
  const context = useContext(OfflineContext)
  if (!context) {
    throw new Error('useOffline must be used within an OfflineProvider')
  }
  return context
}
