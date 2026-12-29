import { afterEach, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { offlineFetch } from '../../../../services/OfflineFetch'
import { latLngToCartesian } from '../../../../utils/geoMath'
import type { GlobeLabelMesh } from '../../../../utils/LabelRenderer'
import {
  loadAncientCities, loadEmpireBorders, loadEmpireBordersForYear, loadRegionLabels,
  removeEmpireFromGlobe, type GlobeRenderContext,
} from '../empireRenderer'

vi.mock('../../../../services/OfflineFetch', () => ({ offlineFetch: vi.fn() }))
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.mocked(offlineFetch).mockReset()
})

const empire = 'egyptian'
const year = -500
const metadata = () => Response.json({ years: [year], defaultYear: year, centroids: {} })
const borders = (date = year) => Response.json({
  date,
  type: 'FeatureCollection', features: [
    { geometry: { type: 'Polygon', coordinates: [[[30, 30], [31, 30], [31, 31], [30, 30]]] } },
  ],
})

function context() {
  return {
    sceneRef: { current: { globe: new THREE.Mesh(), camera: new THREE.PerspectiveCamera(), scene: new THREE.Scene() } },
    allLabelMeshesRef: { current: [] },
    latLngTo3D: latLngToCartesian,
    loadedEmpires: new Set<string>(),
    visibleEmpiresRef: { current: new Set([empire]) },
    onEmpireYearsChangeRef: { current: vi.fn() },
    empireYearsRef: { current: {} }, empireLoadedYearsRef: { current: {} },
    empireLabelsRef: { current: {} }, empireYearOptions: {}, showEmpireLabels: false,
    labelVisibilityStateRef: { current: new Map() }, kmPerPixelRef: { current: 0 }, updateGeoLabelsRef: { current: null },
    pendingBordersRef: { current: {} }, empireLoadAbortRef: { current: {} },
    empireGeoJSONRef: { current: {} }, empirePolygonFeaturesRef: { current: {} },
    empireBorderLinesRef: { current: {} }, empireFillMeshesRef: { current: {} },
    shaderMaterialsRef: { current: [] }, satelliteModeRef: { current: false },
    regionDataRef: { current: {} }, showAncientCities: false,
    ancientCitiesRef: { current: {} }, ancientCitiesDataRef: { current: {} },
    regionLabelsRef: { current: {} },
    setLoadingEmpires: vi.fn(), setLoadedEmpires: vi.fn(), setEmpireYears: vi.fn(),
    setEmpireYearOptions: vi.fn(), setEmpireCentroids: vi.fn(), setEmpireDefaultYears: vi.fn(),
    onEmpirePolygonsLoaded: vi.fn(),
  } as unknown as GlobeRenderContext
}

it.each([
  ['HTTP failure', () => Promise.resolve(new Response('unavailable', { status: 503 }))],
  ['invalid JSON', () => Promise.resolve(new Response('invalid'))],
  ['empty collection', () => Promise.resolve(Response.json({ features: [] }))],
  ['missing geometry', () => Promise.resolve(Response.json({ features: [{}] }))],
  ['offline miss', () => Promise.reject(new Error('not cached'))],
] as const)('does not report missing boundaries as a loaded year after %s', async (_, response) => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata()).mockImplementationOnce(response)
  const ctx = context()
  expect(await loadEmpireBorders(empire, ctx)).toBeUndefined()
  expect(ctx.setLoadedEmpires).not.toHaveBeenCalled()
  expect(ctx.onEmpirePolygonsLoaded).not.toHaveBeenCalled()
  expect(ctx.onEmpireYearsChangeRef.current).not.toHaveBeenCalled()
  expect(warn).toHaveBeenCalledOnce()
})

it.each([
  { years: [year] },
  { years: [], defaultYear: year },
  { years: [year], defaultYear: -400 },
])('does not request a nonexistent year from incomplete metadata %j', async invalid => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(offlineFetch).mockResolvedValueOnce(Response.json(invalid)).mockResolvedValueOnce(borders())
  const ctx = context()
  expect(await loadEmpireBorders(empire, ctx)).toBeUndefined()
  expect(offlineFetch).toHaveBeenCalledOnce()
  expect(ctx.setLoadedEmpires).not.toHaveBeenCalled()
  expect(warn).toHaveBeenCalledOnce()
})

it('publishes the year after its boundaries load', async () => {
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata()).mockResolvedValueOnce(borders())
  const ctx = context()
  expect(await loadEmpireBorders(empire, ctx)).toBe(year)
  expect(ctx.setLoadedEmpires).toHaveBeenCalledOnce()
  expect(ctx.onEmpirePolygonsLoaded).toHaveBeenCalledOnce()
  expect(ctx.onEmpireYearsChangeRef.current).toHaveBeenCalledWith({ [empire]: year })
})

it('keeps the previous boundaries and date when changing the year fails', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata()).mockResolvedValueOnce(borders())
    .mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
  const ctx = context()
  await loadEmpireBorders(empire, ctx)
  expect(await loadEmpireBordersForYear(empire, -400, 0, false, ctx)).toBe(false)
  expect(ctx.empireGeoJSONRef.current[empire].date).toBe(year)
  // The popup already shows the requested year, so it is told which one is still drawn.
  expect(vi.mocked(ctx.onEmpireYearsChangeRef.current!).mock.calls).toEqual([[{ [empire]: year }], [{ [empire]: year }]])
  expect(warn).toHaveBeenCalledOnce()
})

it('restores the last loaded year after a failed slider preview', async () => {
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata()).mockResolvedValueOnce(borders())
    .mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
  const ctx = context()
  vi.mocked(ctx.setEmpireYears).mockImplementation(update => {
    ctx.empireYearsRef.current = update(ctx.empireYearsRef.current)
  })
  await loadEmpireBorders(empire, ctx)
  ctx.empireYearsRef.current = { [empire]: -400 }
  await loadEmpireBordersForYear(empire, -400, 0, false, ctx)
  expect(ctx.empireYearsRef.current[empire]).toBe(year)
})

it('does not replace the current boundaries with an earlier, slower request', async () => {
  let finish!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { finish = resolve })
  vi.mocked(offlineFetch).mockReturnValueOnce(pending).mockResolvedValueOnce(borders(-400))
  const ctx = context()
  const first = loadEmpireBordersForYear(empire, year, 0, false, ctx)
  await loadEmpireBordersForYear(empire, -400, 0, false, ctx)
  finish(borders())
  await first
  expect(ctx.empireGeoJSONRef.current[empire].date).toBe(-400)
  expect(ctx.onEmpirePolygonsLoaded).toHaveBeenCalledTimes(1)
})

it('names the empire although its year changed before the first boundaries arrived', async () => {
  const ink = new Proxy({}, { get: () => () => ({ width: 10 }), set: () => true })
  vi.stubGlobal('document', { createElement: () => ({ getContext: () => ink }) })
  const placed = async (date: number) => Response.json({ ...await borders(date).json(), properties: { centroid: [30, 31] } })
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata())
    .mockImplementationOnce((_, init) => new Promise((_, reject) => {
      init!.signal!.addEventListener('abort', () => reject(init!.signal!.reason))
    }))
    .mockResolvedValueOnce(await placed(-400)).mockResolvedValueOnce(await placed(-300))
  const ctx = context()
  const first = loadEmpireBorders(empire, ctx)
  await vi.waitFor(() => expect(offlineFetch).toHaveBeenCalledTimes(2))
  await loadEmpireBordersForYear(empire, -400, 0, false, ctx)
  expect(await first).toBeUndefined()
  const label = ctx.empireLabelsRef.current[empire]
  expect(label).toBeDefined()
  // Later years keep this label. It moves on its own once the slider rests.
  await loadEmpireBordersForYear(empire, -300, 0, false, ctx)
  expect(ctx.empireLabelsRef.current[empire]).toBe(label)
})

it('does not draw a hidden empire when metadata arrives late', async () => {
  vi.mocked(offlineFetch).mockResolvedValueOnce(metadata()).mockResolvedValueOnce(borders())
  const ctx = context()
  const loading = loadEmpireBorders(empire, ctx)
  ctx.visibleEmpiresRef.current.delete(empire)
  removeEmpireFromGlobe(empire, ctx)
  expect(await loading).toBeUndefined()
  expect(ctx.setLoadedEmpires).not.toHaveBeenCalled()
  expect(ctx.sceneRef.current!.globe.children).toHaveLength(0)
})

it('releases old border geometry and the materials tracked by the animation loop', async () => {
  vi.mocked(offlineFetch).mockResolvedValueOnce(borders()).mockResolvedValueOnce(borders(-400))
  const ctx = context()
  await loadEmpireBordersForYear(empire, year, 0, false, ctx)
  const currentCount = ctx.shaderMaterialsRef.current.length
  expect(currentCount).toBeGreaterThan(0)
  await loadEmpireBordersForYear(empire, -400, 0, false, ctx)
  expect(ctx.shaderMaterialsRef.current).toHaveLength(currentCount)
  removeEmpireFromGlobe(empire, ctx)
  expect(ctx.shaderMaterialsRef.current).toHaveLength(0)
  expect(ctx.empireBorderLinesRef.current[empire]).toBeUndefined()
})

it.each([
  ['regions', loadRegionLabels],
  ['capitals', loadAncientCities],
] as const)('reports HTTP failure for %s without caching the error', async (_, load) => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(offlineFetch).mockResolvedValueOnce(Response.json({ error: 'unavailable' }, { status: 503 }))
  const ctx = context()
  ctx.regionDataRef.current = null
  ctx.showAncientCities = true
  ctx.empireLoadedYearsRef.current[empire] = year
  await load(empire, year, ctx)
  expect(warn).toHaveBeenCalledOnce()
  expect(ctx.ancientCitiesDataRef.current).toEqual({})
  expect(ctx.regionDataRef.current).toBeNull()
})

it('does not replace the region labels for a newer year when an old request finishes', async () => {
  vi.mocked(offlineFetch).mockResolvedValueOnce(Response.json({ [empire]: [] }))
  const ctx = context()
  ctx.regionDataRef.current = null
  ctx.empireLoadedYearsRef.current[empire] = year
  const loading = loadRegionLabels(empire, year, ctx)
  ctx.empireLoadedYearsRef.current[empire] = -400
  const newer = new THREE.Mesh() as GlobeLabelMesh
  ctx.regionLabelsRef.current[empire] = [newer]
  ctx.sceneRef.current!.scene.add(newer)
  await loading
  expect(newer.parent).toBe(ctx.sceneRef.current!.scene)
  expect(ctx.regionLabelsRef.current[empire]).toEqual([newer])
})
