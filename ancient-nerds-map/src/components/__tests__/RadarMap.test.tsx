// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import * as THREE from 'three'
import { afterEach, expect, it, vi } from 'vitest'
import RadarMap, { type RadarMapItem } from '../RadarMap'
import { radarSites, projectRadarSites, nearestRadarSite } from '../radarProjection'

const site = (id: string, lon: number | null, lat: number | null): RadarMapItem => ({
  id, display_name: id, lon, lat, country: null, period_name: null, mention_count: 1,
  enrichment_status: 'enriched', enrichment_score: 70, site_type: null, event_kind: 'new_place',
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('only builds a point cloud for the given undisputed Radar rows, including zero degrees', () => {
  const sites = radarSites([
    site('start', 0, 0), { ...site('paper', 20, -40), event_kind: 'new_evidence' },
    { ...site('held', 14, 33), location_conflict: true }, site('bad', 190, 0),
    site('missing', null, 0), site('NaN', 0, NaN),
  ])
  expect(sites.map(s => [s.id, s.coordinates, s.sourceId])).toEqual([
    ['start', [0, 0], 'new_place'], ['paper', [20, -40], 'new_evidence'],
  ])
})

it('only picks the near hemisphere in pane coordinates and updates after rotation', () => {
  const camera = new THREE.PerspectiveCamera(60, 0.6, 0.01, 100)
  const sites = radarSites([site('front', -90, 0), site('rear', 90, 0), site('rim', 0, 0)])
  const pos = new Float32Array([0, 0, 1, 0, 0, -1, 1, 0, 0])
  for (const z of [2.4, -2.4]) {
    camera.position.set(0, 0, z)
    camera.lookAt(0, 0, 0)
    camera.updateMatrixWorld()
    const projected = projectRadarSites(sites, pos, camera, 360, 600)
    expect(projected.size).toBe(1)
    expect(nearestRadarSite(projected, 181, 296, 10)).toBe(z > 0 ? 'front' : 'rear')
    expect(nearestRadarSite(projected, 0, 0, 10)).toBeNull()
  }
})

it('leaves the list usable with a clear fallback when WebGL is unavailable', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const host = document.createElement('div')
  const root = createRoot(host)
  await act(async () => root.render(<RadarMap items={[]} scan={false} highlightId={null} selectedId={null}
    onHoverItem={vi.fn()} onPinItem={vi.fn()} onViewport={vi.fn()} />))
  expect(host.querySelector('.radar-map-unavailable')?.textContent).toContain('list')
  act(() => root.unmount())
})
