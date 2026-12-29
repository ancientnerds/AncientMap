// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { BasemapCache } from '../../services/BasemapCache'
import { EmpireCache } from '../../services/EmpireCache'
import { OfflineStorage } from '../../services/OfflineStorage'
import { VectorLayerCache } from '../../services/VectorLayerCache'
import { OfflineProvider, useOffline } from '../OfflineContext'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('only advertises empires whose cached files passed the availability check', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const state = {
    sources: {}, basemapQualities: [], basemapQuality: 'none' as const,
    empires: ['roman', 'persian'], lastUpdated: '',
  }
  vi.spyOn(OfflineStorage, 'getDownloadState').mockResolvedValue(state)
  vi.spyOn(OfflineStorage, 'getPendingContributions').mockResolvedValue([])
  vi.spyOn(BasemapCache, 'getCachedItems').mockResolvedValue([])
  vi.spyOn(VectorLayerCache, 'getCachedLayers').mockResolvedValue([])
  vi.spyOn(EmpireCache, 'getCachedEmpires').mockResolvedValue(['persian'])
  const container = document.createElement('div')
  const root = createRoot(container)
  function Availability() {
    return <span>{[...useOffline().cachedEmpireIds].join(',')}</span>
  }
  try {
    await act(async () => root.render(<OfflineProvider><Availability /></OfflineProvider>))
    expect(container.textContent).toBe('persian')
    expect(EmpireCache.getCachedEmpires).toHaveBeenCalledWith(state)
  } finally {
    act(() => root.unmount())
  }
})
