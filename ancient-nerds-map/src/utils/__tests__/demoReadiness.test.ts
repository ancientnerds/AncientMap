import { afterEach, expect, it, vi } from 'vitest'
import { registerGlobeDemoApi, type GlobeDemoRefs } from '../demoApi'

afterEach(() => { vi.unstubAllGlobals() })

it('keeps the recorder waiting when Mapbox has no view from which to sample a frame', () => {
  vi.stubGlobal('window', { location: { search: '?demo=1' } })
  const mapboxServiceRef: GlobeDemoRefs['mapboxServiceRef'] = { current: null }
  registerGlobeDemoApi({ mapboxServiceRef } as GlobeDemoRefs)
  const ready = window.__DEMO!.mapboxTilesLoaded!
  expect.soft(ready()).toBe(false)
  mapboxServiceRef.current = { getMap: () => null }
  expect.soft(ready()).toBe(false)
  let loaded = false
  mapboxServiceRef.current = { getMap: () => ({ areTilesLoaded: () => loaded }) }
  expect(ready()).toBe(false)
  loaded = true
  expect(ready()).toBe(true)
})

it('reports an unavailable camera separately from a real position over (0,0)', () => {
  vi.stubGlobal('window', { location: { search: '?demo=1' } })
  const sceneRef: GlobeDemoRefs['sceneRef'] = { current: null }
  registerGlobeDemoApi({ sceneRef, cameraAnimationRef: { current: null } } as GlobeDemoRefs)
  const read = window.__DEMO!.getCameraState!
  expect.soft(read).toThrow(/camera/i)
  sceneRef.current = {
    camera: { position: { x: 2, y: 0, z: 0, length: () => 2, set: vi.fn(), setLength: vi.fn() }, lookAt: vi.fn() },
    controls: { update: vi.fn() },
  }
  expect(read()).toEqual({ distance: 2, lat: 0, lng: 0, animating: false })
})
