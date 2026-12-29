import { afterEach, expect, it, vi } from 'vitest'
import type { SiteData } from '../../../../data/sites'
import type { MapboxGlobeService, MapboxMarkerData } from '../../../../services/MapboxGlobeService'
import { createMeasurementsSyncEffect, createSitesSyncEffect } from '../mapboxEffects'
import { applyProximityColors, createSitePoints } from '../sitesRenderer'

afterEach(() => { vi.unstubAllGlobals() })

const site: SiteData = {
  id: 'undated', title: '', period: 'Unknown', location: 'Cairo, Egypt', category: 'Unknown',
  sourceId: 'example', description: '', coordinates: [30, 30],
}

function render(sites: SiteData[]) {
  vi.stubGlobal('window', { devicePixelRatio: 1, innerHeight: 1080 })
  const setSites = vi.fn<(markers: MapboxMarkerData[]) => void>()
  const service = { getIsInitialized: () => true, setSites } as unknown as MapboxGlobeService
  createSitesSyncEffect({
    showMapbox: true, sites, filterMode: 'age', mapboxServiceRef: { current: service },
  })
  const globe = createSitePoints({
    sites, filterMode: 'age', sourceColors: {}, countryColors: {}, dotSize: 6,
    contextIsOffline: false, cachedSourceIds: new Set(), isSatelliteMode: false,
    dotsAnimationComplete: true,
  })
  return { globe, markers: setSites.mock.calls[0][0] }
}

it('keeps invalid coordinates out of both renderers while preserving zero', () => {
  const { globe, markers } = render([
    { ...site, id: 'zero', coordinates: [0, 0] },
    { ...site, id: 'nan', coordinates: [NaN, 0] },
    { ...site, id: 'infinite', coordinates: [1, Infinity] },
    { ...site, id: 'invalid latitude', coordinates: [1, 100] },
    { ...site, id: 'invalid longitude', coordinates: [-181, 1] },
  ])
  expect(markers.map(marker => marker.id)).toEqual(['zero'])
  expect(globe?.validSites.map(site => site.id)).toEqual(['zero'])
})

it('shows missing dates in grey and distinguishes a known zero date in both renderers', () => {
  const { globe, markers } = render([site, { ...site, id: 'dated', periodStart: 0 }])
  expect(markers[0].color).toBe('#9ca3af')
  expect(markers[1].color).not.toEqual(markers[0].color)
  const bytes = Array.from(globe!.baseColors, c => Math.round(c * 255))
  const hex = bytes.map(value => value.toString(16).padStart(2, '0')).join('')
  expect(hex).toEqual(markers.map(marker => marker.color.slice(1)).join(''))
})

it('keeps dots inside a 10 km search circle bright, including at the date line', () => {
  const { globe } = render([
    { ...site, id: 'center', coordinates: [179.99, 0] },
    { ...site, id: 'inside', coordinates: [-179.95, 0] },
    { ...site, id: 'outside', coordinates: [-179.90, 0] },
  ])
  const { positions3D, baseColors } = globe!
  const colors = new Float32Array(baseColors.length)
  const back = new Float32Array(baseColors.length)
  applyProximityColors(179.99, 0, 10, positions3D, baseColors, colors, back)
  expect(colors.slice(0, 6)).toEqual(baseColors.slice(0, 6))
  expect(colors[6]).toBeLessThan(baseColors[6])
  expect(back).toEqual(colors)
  applyProximityColors(null, null, 10, positions3D, baseColors, colors, back)
  expect(colors).toEqual(baseColors)
  expect(back).toEqual(baseColors)
})

it('shows finite distances for antipodal points on completed and pending Mapbox measurements', () => {
  const setMeasurementLines = vi.fn()
  const service = { getIsInitialized: () => true, setMeasurementLines } as unknown as MapboxGlobeService
  const points: [[number, number], [number, number]] = [[0, 8], [180, -8]]
  createMeasurementsSyncEffect({
    showMapbox: true, mapboxServiceRef: { current: service }, measureUnit: 'km',
    measurements: [{ id: '1', points, snapped: [false, false], color: '#ffffff' }],
    currentMeasurePoints: points.map(coords => ({ coords, snapped: false })),
  })
  expect(setMeasurementLines.mock.calls[0][0]).toMatchObject([
    { label: '20015.1 km' }, { label: '20015.1 km' },
  ])
})
