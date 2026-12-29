/**
 * The popup's minimap shows the boundary of the requested empire and year or
 * says that it could not. A request that was superseded, a year chosen while
 * Mapbox was still busy and a failed request all left another year's boundary
 * (or a bare map) under the label of the current one.
 *
 * @vitest-environment jsdom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const fake = vi.hoisted(() => {
  type Handler = (e?: unknown) => void
  type Source = { data: unknown; setData: (data: unknown) => void }
  const maps: FakeMap[] = []
  class FakeMap {
    handlers = new Map<string, Handler[]>()
    sources = new Map<string, Source>()
    paint = new Map<string, Record<string, unknown>>()
    busy = false
    removed = false
    scrollZoom = { enable() {} }
    dragPan = { enable() {} }
    doubleClickZoom = { enable() {} }
    fitBounds = vi.fn()
    constructor() { maps.push(this) }
    on(event: string, handler: Handler) {
      this.handlers.set(event, [...(this.handlers.get(event) ?? []), handler])
      return this
    }
    once(event: string, handler: Handler) { return this.on(event, handler) }
    fire(event: string, payload?: unknown) {
      for (const handler of this.handlers.get(event) ?? []) handler(payload)
    }
    /** Like Style#loaded(): false while a source or tile is still loading. */
    isStyleLoaded() { return !this.busy }
    addSource(id: string, { data }: { data: unknown }) {
      const source: Source = { data, setData(next) { source.data = next } }
      this.sources.set(id, source)
    }
    getSource(id: string) {
      if (this.removed) throw new Error('map was removed')
      return this.sources.get(id)
    }
    addLayer({ id, paint }: { id: string; paint: Record<string, unknown> }) { this.paint.set(id, { ...paint }) }
    getLayer(id: string) { return this.paint.get(id) }
    setPaintProperty(id: string, name: string, value: unknown) { this.paint.get(id)![name] = value }
    resize() {}
    remove() { this.removed = true }
  }
  return { maps, FakeMap, token: 'pk.test' }
})

vi.mock('mapbox-gl', () => ({ default: { accessToken: '', Map: fake.FakeMap } }))
vi.mock('mapbox-gl/dist/mapbox-gl.css', () => ({}))
vi.mock('../../config/mapboxConstants', () => ({ MAPBOX: { get ACCESS_TOKEN() { return fake.token } } }))
vi.mock('../../utils/mapboxTheme', async importOriginal => ({
  ...await importOriginal<typeof import('../../utils/mapboxTheme')>(),
  applyDarkTealTheme: vi.fn(),
  setupDarkFog: vi.fn(),
}))

import EmpireMinimap from '../EmpireMinimap'

const boundary = (name: string) => ({
  type: 'FeatureCollection',
  features: [{ type: 'Feature', properties: { name }, geometry: { type: 'Polygon', coordinates: [[[0, 0], [10, 0], [10, 10], [0, 0]]] } }],
})

/** Every request stays open until the test answers it by its URL. */
const open = new Map<string, (response: Response) => void>()
const request = vi.fn((url: string) => new Promise<Response>(resolve => { open.set(url, resolve) }))
const file = (empire: string, year: number) => `/data/historical/${empire}/${year}.geojson`

let root: Root
let container: HTMLElement

const show = (year: number, empireId = 'roman', empireColor = 0xff0000) => act(async () => {
  root.render(<EmpireMinimap empireId={empireId} year={year} empireColor={empireColor} />)
})
const fireMap = (event: string, payload?: unknown) => act(async () => fake.maps[0].fire(event, payload))
async function answer(empire: string, year: number, response = Response.json(boundary(`${empire} ${year}`))) {
  const resolve = open.get(file(empire, year))
  expect(resolve, `request for ${empire} ${year}`).toBeDefined()
  await act(async () => { resolve!(response); await new Promise(done => setTimeout(done, 0)) })
}
const drawn = () => {
  const data = fake.maps[0].sources.get('empire-boundaries')?.data as ReturnType<typeof boundary> | undefined
  return data?.features[0]?.properties.name
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('fetch', request)
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.spyOn(console, 'error').mockImplementation(() => {})
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  container.remove()
  fake.maps.length = 0
  fake.token = 'pk.test'
  open.clear()
  request.mockClear()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('draws the year chosen last although the earlier one answers later', async () => {
  await show(100)
  await fireMap('load')
  await show(117)
  await answer('roman', 117)
  expect(drawn()).toBe('roman 117')
  await answer('roman', 100)
  expect(drawn()).toBe('roman 117')
  expect(container.textContent).toBe('')
})

it('replaces the previous empire when both are shown for the same year', async () => {
  await show(100)
  await fireMap('load')
  await answer('roman', 100)
  await show(100, 'parthian')
  await answer('parthian', 100)
  expect(drawn()).toBe('parthian 100')
})

it('ignores the previous empire when it answers last', async () => {
  await show(100)
  await fireMap('load')
  await show(100, 'parthian')
  await answer('parthian', 100)
  await answer('roman', 100)
  expect(drawn()).toBe('parthian 100')
})

it('opens with the year chosen while the map was still loading', async () => {
  await show(100)
  await show(117)
  await fireMap('load')
  await answer('roman', 117)
  expect(drawn()).toBe('roman 117')
})

it('follows a year change while tiles are still loading', async () => {
  await show(100)
  await fireMap('load')
  await answer('roman', 100)
  fake.maps[0].busy = true
  await show(117)
  await answer('roman', 117)
  expect(drawn()).toBe('roman 117')
})

it.each([
  ['a missing file', () => new Response('', { status: 404 })],
  ['a damaged file', () => new Response('<html>')],
  ['a file without boundaries', () => Response.json({ type: 'FeatureCollection', features: [] })],
])('says that the boundaries are unavailable after %s until a year loads', async (_, response) => {
  await show(100)
  await fireMap('load')
  await answer('roman', 100)
  await show(117)
  await answer('roman', 117, response())
  expect(container.textContent).toBe('Boundaries unavailable')
  expect(console.warn).toHaveBeenCalled()

  await show(138)
  await answer('roman', 138)
  expect(container.textContent).toBe('')
  expect(drawn()).toBe('roman 138')
})

it('says that the map is unavailable when its style cannot load', async () => {
  await show(100)
  await fireMap('error', { error: new Error('tile'), sourceId: 'composite' })
  expect(container.textContent).toBe('')
  await fireMap('error', { error: new Error('Unauthorized') })
  expect(container.textContent).toBe('Map unavailable')
  expect(console.error).toHaveBeenCalledTimes(2)
})

it('keeps the map when only a sprite fails after the style has loaded', async () => {
  await show(100)
  await fireMap('style.load')
  await fireMap('error', { error: new Error('sprite') })
  await fireMap('load')
  await answer('roman', 100)
  expect(container.textContent).toBe('')
  expect(drawn()).toBe('roman 100')
})

it('says that the map is unavailable without an access token', async () => {
  fake.token = ''
  await show(100)
  expect(fake.maps).toHaveLength(0)
  expect(container.textContent).toBe('Map unavailable')
})

it('paints a changed color without another request', async () => {
  await show(100)
  await fireMap('load')
  await answer('roman', 100)
  expect(fake.maps[0].paint.get('empire-fill')).toEqual({ 'fill-color': 'rgba(255, 0, 0, 0.15)', 'fill-opacity': 1 })
  expect(fake.maps[0].paint.get('empire-border')).toEqual({ 'line-color': 'rgba(255, 0, 0, 0.9)', 'line-width': 2 })
  await show(100, 'roman', 0x0000ff)
  expect(fake.maps[0].paint.get('empire-fill')!['fill-color']).toBe('rgba(0, 0, 255, 0.15)')
  expect(fake.maps[0].paint.get('empire-border')!['line-color']).toBe('rgba(0, 0, 255, 0.9)')
  expect(request).toHaveBeenCalledTimes(1)
})

it('drops an answer that arrives after the popup was closed', async () => {
  await show(100)
  await fireMap('load')
  await act(async () => root.render(null))
  await answer('roman', 100)
  expect(console.warn).not.toHaveBeenCalled()
})
