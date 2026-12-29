/**
 * @vitest-environment jsdom
 *
 * MapboxGlobeService across a style change (dark <-> satellite).
 *
 * The fake map follows mapbox-gl 3.18, checked against the real library with a
 * stubbed WebGL context (2026-12-29):
 * - setStyle(url) requests the JSON and keeps the old style and its layers on
 *   screen. The answer cannot be diffed (other sprites), so a new style object
 *   replaces the old one. It has no layers and addSource throws "Style is not
 *   done loading" until its own 'style.load'.
 * - A failed request leaves the old style in place.
 * - An answer with the same style IS diffed: our layers go, no 'style.load'.
 * - Every setStyle asks the style of that moment and writes its URL into that
 *   style's globalId at once. An answer for a style that has been replaced since
 *   still replaces the current one, unless it can be diffed.
 * - Layer listeners belong to the map and survive a style change.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const fake = vi.hoisted(() => {
  type Handler = (e?: unknown) => void
  type Data = { features: Array<{ properties: Record<string, unknown>; geometry: { type: string; coordinates: unknown } }> }
  const maps: FakeMap[] = []

  class FakeStyle {
    loaded = false
    layers = new Map<string, { id: string; source?: string }>()
    sources = new Map<string, { data?: Data; setData: (data: Data) => void }>()
    globalId: string
    constructor(readonly url: string) { this.globalId = url }
  }

  class FakeMap {
    style: FakeStyle
    handlers = new Map<string, Handler[]>()
    layerHandlers: Array<{ type: string; layer: string; handler: Handler }> = []
    requests: Array<{ url: string; from: FakeStyle }> = []
    canvas = { width: 0, height: 0, clientWidth: 0, clientHeight: 0, style: { cursor: '' } }
    setFog = vi.fn()
    setPaintProperty = vi.fn()
    terrain: unknown = null
    constructor(options: { style: string }) {
      this.style = new FakeStyle(options.style)
      maps.push(this)
    }
    on(type: string, target: string | Handler, handler?: Handler) {
      if (typeof target === 'string') this.layerHandlers.push({ type, layer: target, handler: handler! })
      else this.handlers.set(type, [...(this.handlers.get(type) ?? []), target])
      return this
    }
    once(type: string, handler: Handler) {
      const wrapped: Handler = e => {
        this.handlers.set(type, (this.handlers.get(type) ?? []).filter(h => h !== wrapped))
        handler(e)
      }
      return this.on(type, wrapped)
    }
    fire(type: string, e?: unknown) {
      for (const handler of this.handlers.get(type) ?? []) handler(e)
    }
    /** The pointer is on a drawn feature of `layer`. */
    fireOnLayer(type: string, layer: string, e: unknown) {
      if (!this.style.layers.has(layer)) return
      for (const h of this.layerHandlers) if (h.type === type && h.layer === layer) h.handler(e)
    }

    setStyle(url: string, options?: { diff?: boolean }) {
      if (options?.diff === false) this.style = new FakeStyle(url)
      else {
        this.style.globalId = url
        this.requests.push({ url, from: this.style })
      }
    }
    /** The JSON of the oldest open request arrives. */
    answer() {
      const { url, from } = this.requests.shift()!
      if (from.loaded && from.url === url) {
        from.layers.clear()
        from.sources.clear()
      } else {
        this.style = new FakeStyle(url)
      }
    }
    failRequest() {
      this.requests.shift()
      this.fire('error', { type: 'error', error: new Error('Failed to fetch') })
    }
    finishStyle() {
      this.style.loaded = true
      this.fire('style.load')
    }

    private checkLoaded() {
      if (!this.style.loaded) throw new Error('Style is not done loading')
    }
    getLayer(id: string) { return this.style.layers.get(id) }
    getSource(id: string) { return this.style.sources.get(id) }
    addLayer(layer: { id: string }) {
      this.checkLoaded()
      this.style.layers.set(layer.id, layer)
    }
    addSource(id: string, source: { data?: Data }) {
      this.checkLoaded()
      const entry = { data: source.data, setData: (data: Data) => { entry.data = data } }
      this.style.sources.set(id, entry)
    }
    removeLayer(id: string) { this.style.layers.delete(id) }
    removeSource(id: string) { this.style.sources.delete(id) }
    setTerrain(terrain: unknown) {
      this.checkLoaded()
      this.terrain = terrain
    }
    getCanvas() { return this.canvas }
    /** 100 CSS px per degree, the point 0/0 in the middle of the container. */
    unproject([x, y]: [number, number]) {
      return { lng: (x - this.canvas.clientWidth / 2) / 100, lat: (this.canvas.clientHeight / 2 - y) / 100 }
    }
    remove() {}
  }
  return { maps, FakeMap }
})

vi.mock('mapbox-gl', () => ({ default: { accessToken: '', Map: fake.FakeMap } }))
vi.mock('mapbox-gl/dist/mapbox-gl.css', () => ({}))

import { MapboxGlobeService } from '../MapboxGlobeService'
import { haversineDistance } from '../../utils/geoMath'

const DARK = 'mapbox://styles/mapbox/dark-v11'
const SATELLITE = 'mapbox://styles/mapbox/satellite-v9'

type FakeMap = InstanceType<typeof fake.FakeMap>

async function start(): Promise<{ service: MapboxGlobeService; map: FakeMap }> {
  const service = new MapboxGlobeService()
  const init = service.initialize(document.createElement('div'), 'dark')
  const map = fake.maps[0]
  map.finishStyle()
  map.fire('load')
  await init
  return { service, map }
}

/** The style asked for with setStyle arrives and finishes. */
function reload(map: FakeMap) {
  map.answer()
  map.finishStyle()
}

const polygon = (name: string) => ({
  features: [{ type: 'Feature', properties: { name }, geometry: { type: 'Polygon', coordinates: [] } }],
})

/** How each kind of layer data is set, emptied and recognised on the map. */
const LAYERS = [
  {
    kind: 'sites', source: 'sites', layers: ['sites-shadow', 'sites-circles'],
    set: (s: MapboxGlobeService, id: string) => s.setSites([{ id, longitude: 30, latitude: 0, color: '#dddddd' }]),
    empty: (s: MapboxGlobeService) => s.setSites([]), clear: (s: MapboxGlobeService) => s.clearSites(), key: 'id',
  },
  {
    kind: 'selection rings', source: 'selection-rings', layers: ['selection-rings'],
    set: (s: MapboxGlobeService, id: string) => s.setSelectedSites([{ id, lng: 30, lat: 0 }]),
    empty: (s: MapboxGlobeService) => s.setSelectedSites([]), clear: (s: MapboxGlobeService) => s.clearSelectedSites(), key: 'id',
  },
  {
    kind: 'measurements', source: 'measurements', layers: ['measurement-lines', 'measurement-points-ring'],
    set: (s: MapboxGlobeService, id: string) => s.setMeasurementLines([{ id, start: [0, 0], end: [1, 1], color: '#f59e0b' }]),
    empty: (s: MapboxGlobeService) => s.setMeasurementLines([]), clear: (s: MapboxGlobeService) => s.clearMeasurements(), key: 'id',
  },
  {
    kind: 'search radius', source: 'proximity', layers: ['proximity-circle-fill', 'proximity-circle-stroke', 'proximity-center'],
    set: (s: MapboxGlobeService, id: string) => s.setProximityCircle([id === 'old' ? 10 : 20, 40], 25),
    empty: (s: MapboxGlobeService) => s.setProximityCircle(null), clear: (s: MapboxGlobeService) => s.clearProximityCircle(), key: null,
  },
  {
    kind: 'empire borders', source: 'empire-borders', layers: ['empire-borders-fill', 'empire-borders-line'],
    set: (s: MapboxGlobeService, id: string) => s.setEmpireBorders([{ empireId: id, geojson: polygon(id), color: 0xff0000, visible: true }]),
    empty: (s: MapboxGlobeService) => s.setEmpireBorders([]), clear: (s: MapboxGlobeService) => s.clearEmpireBorders(), key: 'empireId',
  },
  {
    kind: 'geological layers', source: 'geological-layers', layers: ['geological-fill', 'geological-line', 'geological-points'],
    set: (s: MapboxGlobeService, id: string) => s.setGeologicalLayers([{ id, geojson: polygon(id), color: 0xff0000 }]),
    empty: (s: MapboxGlobeService) => s.setGeologicalLayers([]), clear: (s: MapboxGlobeService) => s.clearGeologicalLayers(), key: 'layerId',
  },
] as const

type Layer = (typeof LAYERS)[number]

/** 'old', 'new' or undefined: which data the map shows for this kind. */
function shown(map: FakeMap, layer: Layer): string | undefined {
  const features = map.getSource(layer.source)?.data?.features
  if (!features?.length || !layer.layers.every(id => map.getLayer(id))) return undefined
  if (layer.key === null) {
    const center = features.find(f => f.geometry.type === 'Point')!.geometry.coordinates as [number, number]
    return center[0] === 10 ? 'old' : 'new'
  }
  return String(features[0].properties[layer.key])
}

beforeEach(() => {
  fake.maps.length = 0
  vi.spyOn(console, 'error').mockImplementation(() => {})
})

describe.each(LAYERS)('a style change keeps the $kind', layer => {
  it('as they were', async () => {
    const { service, map } = await start()
    layer.set(service, 'old')
    service.setStyle('satellite')
    reload(map)
    expect(map.style.url).toBe(SATELLITE)
    expect(shown(map, layer)).toBe('old')
  })

  it('as last set while the old style is still on screen', async () => {
    const { service, map } = await start()
    layer.set(service, 'old')
    service.setStyle('satellite')
    layer.set(service, 'new')
    expect(shown(map, layer)).toBe('new')
    reload(map)
    expect(shown(map, layer)).toBe('new')
  })

  it('as last set while the new style is loading', async () => {
    const { service, map } = await start()
    layer.set(service, 'old')
    service.setStyle('satellite')
    map.answer()
    layer.set(service, 'new')
    map.finishStyle()
    expect(shown(map, layer)).toBe('new')
  })

  it('when the first data arrives while the style changes', async () => {
    const { service, map } = await start()
    service.setStyle('satellite')
    layer.set(service, 'new')
    reload(map)
    expect(shown(map, layer)).toBe('new')
  })

  it.each(['empty', 'clear'] as const)('gone after %s while the style changes', async how => {
    const { service, map } = await start()
    layer.set(service, 'old')
    service.setStyle('satellite')
    layer[how](service)
    reload(map)
    expect(shown(map, layer)).toBeUndefined()

    layer.set(service, 'old')
    service.setStyle('dark')
    map.answer()
    layer[how](service)
    map.finishStyle()
    expect(shown(map, layer)).toBeUndefined()
  })
})

it('keeps the radius of the search circle', async () => {
  const { service, map } = await start()
  service.setProximityCircle([10, 40], 25)
  const drawn = map.getSource('proximity')!.data
  service.setStyle('satellite')
  reload(map)
  expect(map.getSource('proximity')?.data).toEqual(drawn)
})

it('takes a terrain change while the new style is loading', async () => {
  const { service, map } = await start()
  service.setStyle('satellite')
  map.answer()
  service.setTerrain(1.5)
  map.finishStyle()
  expect(map.terrain).toEqual({ source: 'mapbox-dem', exaggeration: 1.5 })
})

describe('listeners', () => {
  it('reports one click and one hover per event after several style changes', async () => {
    const { service, map } = await start()
    const clicked = vi.fn()
    const hovered = vi.fn()
    service.onSiteClick(clicked)
    service.onSiteHover(hovered)
    LAYERS[0].set(service, 'one')
    const before = map.layerHandlers.length

    for (const style of ['satellite', 'dark', 'satellite'] as const) {
      service.setStyle(style)
      reload(map)
    }
    const event = { features: [{ properties: { id: 'one' } }], point: { x: 5, y: 6 } }
    map.fireOnLayer('click', 'sites-circles', event)
    map.fireOnLayer('mousemove', 'sites-circles', event)
    map.fireOnLayer('mouseleave', 'sites-circles', {})

    expect(clicked.mock.calls).toEqual([['one']])
    expect(hovered.mock.calls).toEqual([['one', 5, 6], [null, 0, 0]])
    expect(map.layerHandlers).toHaveLength(before)
  })

  it('does not collect style listeners', async () => {
    const { service, map } = await start()
    const count = () => (map.handlers.get('style.load') ?? []).length
    const before = count()
    for (let i = 0; i < 3; i++) {
      service.setStyle('satellite')
      map.failRequest()
      service.setStyle('dark')
    }
    expect(count()).toBe(before)
  })
})

describe('a style switched back before it has arrived', () => {
  it('ends on the style chosen last, with its layers', async () => {
    const { service, map } = await start()
    LAYERS[0].set(service, 'one')
    service.setStyle('satellite')
    service.setStyle('dark')
    while (map.requests.length) {
      map.answer()
      map.finishStyle()
    }
    expect(map.style.url).toBe(DARK)
    expect(shown(map, LAYERS[0])).toBe('one')
  })

  it('does so while the new style is loading', async () => {
    const { service, map } = await start()
    LAYERS[0].set(service, 'one')
    service.setStyle('satellite')
    map.answer()
    map.setFog.mockClear()
    service.setStyle('dark')
    map.finishStyle()
    while (map.requests.length) {
      map.answer()
      map.finishStyle()
    }
    expect(map.style.url).toBe(DARK)
    expect(shown(map, LAYERS[0])).toBe('one')
    expect(map.setFog).toHaveBeenCalled()
  })

  it('is not misled by a late answer after four switches', async () => {
    const { service, map } = await start()
    LAYERS[0].set(service, 'one')
    service.setStyle('satellite')
    service.setStyle('dark')
    service.setStyle('satellite')
    map.answer()
    service.setStyle('dark')
    while (map.requests.length) {
      map.answer()
      map.finishStyle()
    }
    expect(map.style.url).toBe(DARK)
    expect(shown(map, LAYERS[0])).toBe('one')
  })

  it('keeps the layers when the request for the other style had failed', async () => {
    const { service, map } = await start()
    LAYERS[0].set(service, 'one')
    service.setStyle('satellite')
    map.failRequest()
    LAYERS[0].set(service, 'two')
    expect(shown(map, LAYERS[0])).toBe('two')

    service.setStyle('dark')
    while (map.requests.length) map.answer()
    expect(map.style.url).toBe(DARK)
    expect(shown(map, LAYERS[0])).toBe('two')

    service.setStyle('satellite')
    reload(map)
    expect(map.style.url).toBe(SATELLITE)
    expect(shown(map, LAYERS[0])).toBe('two')
  })
})

describe('a style that cannot be loaded', () => {
  async function watch() {
    const { service, map } = await start()
    let failed = false
    service.onStyleFailed(value => { failed = value })
    return { service, map, failed: () => failed }
  }

  it('is reported until a later attempt has loaded it', async () => {
    const { service, map, failed } = await watch()
    service.setStyle('satellite')
    expect(failed()).toBe(false)
    map.failRequest()
    expect(failed()).toBe(true)

    service.setStyle('dark')
    expect(failed()).toBe(false)
    service.setStyle('satellite')
    map.failRequest()
    expect(failed()).toBe(true)

    service.setStyle('dark')
    service.setStyle('satellite')
    reload(map)
    expect(failed()).toBe(false)
  })

  it('is no longer reported once a parallel request has loaded it', async () => {
    const { service, map, failed } = await watch()
    service.setStyle('satellite')
    service.setStyle('dark')
    service.setStyle('satellite')
    map.failRequest()
    expect(failed()).toBe(true)
    reload(map)
    expect(failed()).toBe(false)
  })

  it('is not reported when the user has already switched back', async () => {
    const { service, map, failed } = await watch()
    service.setStyle('satellite')
    service.setStyle('dark')
    map.failRequest()
    expect(failed()).toBe(false)
  })

  it('is told apart from failed tiles and from a failed sprite of a loaded style', async () => {
    const { service, map, failed } = await watch()
    service.setStyle('satellite')
    map.fire('error', { type: 'error', error: new Error('tile 503'), sourceId: 'composite' })
    expect(failed()).toBe(false)
    reload(map)
    map.fire('error', { type: 'error', error: new Error('sprite 503') })
    expect(failed()).toBe(false)
  })
})

it('refuses a recording style that is not a mapbox:// URL', async () => {
  const { service, map } = await start()
  expect(() => service.setStyleUrl('https://example.org/style.json?key=1')).toThrow('Not a mapbox:// style URL')
  service.setStyleUrl('mapbox://styles/mapbox/satellite-streets-v12')
  reload(map)
  expect(map.style.url).toBe('mapbox://styles/mapbox/satellite-streets-v12')
  expect(map.requests).toHaveLength(0)
})

it.each([1, 2, 3])('measures the scale bar in CSS pixels at a device pixel ratio of %d', async ratio => {
  const { service, map } = await start()
  Object.assign(map.canvas, { clientWidth: 1000, clientHeight: 600, width: 1000 * ratio, height: 600 * ratio })
  const unproject = vi.spyOn(map, 'unproject')

  const bar = service.getScaleBar()

  expect(unproject.mock.calls).toEqual([[[450, 300]], [[550, 300]]])
  const kmPerPixel = haversineDistance(0, -0.5, 0, 0.5) / 100
  expect(bar).toEqual({ km: 200, pixels: Math.round(200 / kmPerPixel) })
})
