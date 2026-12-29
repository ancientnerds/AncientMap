import { useState, useCallback, useEffect } from 'react'
import type { SiteData } from '../../../data/sites'
import { config } from '../../../config'
import { API_SITES_CACHE_NAMES } from '../../../pwa/runtimeCaching'
import { validCoordinatePair } from '../../../utils/coordinateParser'

interface UseAdminModeOptions {
  site: SiteData
  onSiteUpdate?: (siteId: string, updatedSite: SiteData) => void
  authToken?: string | null
}

interface UseAdminModeReturn {
  // State
  canSave: boolean
  editedSite: SiteData | null
  isSaving: boolean
  saveError: string | null

  // Handlers
  enterAdminMode: () => void
  handleSave: () => Promise<void>
  handleCancelEdit: () => void
  setEditedSite: (site: SiteData | null) => void
}

export function useAdminMode({
  site,
  onSiteUpdate,
  authToken
}: UseAdminModeOptions): UseAdminModeReturn {
  const [editedSite, setEditedSite] = useState<SiteData | null>(null)
  const [isSaving, setIsSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const canSave = !isSaving && editedSite?.id === site.id
    && validCoordinatePair(editedSite.coordinates[1], editedSite.coordinates[0])

  useEffect(() => {
    setEditedSite(null)
    setSaveError(null)
  }, [site.id, authToken])

  // Enter admin mode directly (no PIN step)
  const enterAdminMode = useCallback(() => {
    setEditedSite({ ...site })
  }, [site])

  // Admin mode save handler
  const handleSave = useCallback(async () => {
    if (!editedSite || !canSave) return
    setIsSaving(true)
    setSaveError(null)
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' }
      if (authToken) headers['Authorization'] = `Bearer ${authToken}`

      const response = await fetch(`${config.api.baseUrl}/sites/${editedSite.id}`, {
        method: 'PUT',
        headers,
        body: JSON.stringify(editedSite)
      })
      if (response.ok) {
        // Clear the Service Worker caches of the sites API to ensure fresh data on refresh
        if ('caches' in window) {
          try {
            for (const cacheName of API_SITES_CACHE_NAMES) {
              const cache = await caches.open(cacheName)
              const keys = await cache.keys()
              await Promise.all(keys.map(key => cache.delete(key)))
            }
          } catch (e) {
            console.warn('[Admin] Could not clear SW cache:', e)
          }
        }
        // Credits and citation markers belong to the previous description.
        const updated = editedSite.description === site.description ? editedSite : {
          ...editedSite,
          descriptionCitations: undefined,
          descriptionAi: undefined,
          descriptionAttribution: undefined,
          bestWikiUrl: undefined,
          sourceLanguage: undefined,
        }
        onSiteUpdate?.(updated.id, updated)
        setEditedSite(null)
      } else {
        const err = await response.json()
        setSaveError(typeof err.detail === 'string' ? err.detail : err.message || `Failed to save (HTTP ${response.status})`)
      }
    } catch (err) {
      console.error('Failed to save:', err)
      setSaveError('Network error - failed to save')
    }
    setIsSaving(false)
  }, [editedSite, site, canSave, onSiteUpdate, authToken])

  // Cancel admin edit
  const handleCancelEdit = useCallback(() => {
    setEditedSite(null)
    setSaveError(null)
  }, [])

  return {
    // State
    canSave,
    editedSite,
    isSaving,
    saveError,

    // Handlers
    enterAdminMode,
    handleSave,
    handleCancelEdit,
    setEditedSite
  }
}
