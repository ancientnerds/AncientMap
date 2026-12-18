// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import RadarMap, { type RadarMapItem } from '../RadarMap'

const state = vi.hoisted(() => ({
  listeners: new Map<string, (event?: object) => void>(),
  points: vi.fn(),
  line: vi.fn(),
  query: vi.fn(() => [{ properties: { id: 'site' } }]),
}))

vi.mock('../../config/mapboxConstants', () => ({ MAPBOX: { ACCESS_TOKEN: 'test' } }))
vi.mock('../../utils/mapboxTheme', () => ({ setupDarkFog() {}, applyDarkTealTheme() {} }))
vi.mock('mapbox-gl', () => ({ default: {
  Map: class {
    style = true
    on(key: string, fn: () => void) { state.listeners.set(key, fn) }
    off(key: string) { state.listeners.delete(key) }
    addSource() {}
    addLayer() {}
    getSource(key: string) {
      if (!this.style) throw new Error('Already disposed')
      return { setData: key === 'radar-sites' ? state.points : state.line }
    }
    getContainer() { return { clientWidth: 700 } }
    remove() { this.style = false }
    setFeatureState() {}
    removeFeatureState() {}
    isSourceLoaded() { return true }
    queryRenderedFeatures = state.query
  },
} }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
  state.listeners.clear()
})

it('queries only after rendering and keeps the point source stable while the user hovers', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  let intersect!: (entries: { isIntersecting: boolean }[]) => void
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback: typeof intersect) { intersect = callback }
    observe() {}
    disconnect() {}
  })
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  const root = createRoot(document.createElement('div'))
  const onViewport = vi.fn()
  const items = [{ id: 'site', lon: 12, lat: 20 }] as RadarMapItem[]
  const draw = (hover: string | null) => root.render(<RadarMap items={items} scan highlightId={hover}
    selectedId={null} onHoverItem={vi.fn()} onPinItem={vi.fn()} onViewport={onViewport} />)

  await act(async () => draw(null))
  act(() => state.listeners.get('load')!())
  act(() => state.listeners.get('sourcedata')!({ sourceId: 'radar-sites' }))
  expect(state.query).not.toHaveBeenCalled()
  act(() => state.listeners.get('render')!())
  expect(onViewport).toHaveBeenCalledWith(new Set(['site']))
  act(() => state.listeners.get('render')!())
  expect(state.query).toHaveBeenCalledTimes(1)
  await act(async () => draw('site'))
  expect(state.points).toHaveBeenCalledTimes(1)
  expect(requestAnimationFrame).toHaveBeenCalledTimes(1)
  act(() => intersect([{ isIntersecting: false }]))
  expect(cancelAnimationFrame).toHaveBeenCalledTimes(1)
  act(() => intersect([{ isIntersecting: true }]))
  expect(requestAnimationFrame).toHaveBeenCalledTimes(2)
  act(() => root.unmount())
  expect(cancelAnimationFrame).toHaveBeenCalledTimes(2)
})
