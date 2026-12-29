/**
 * EmpireMinimap - Interactive Mapbox map showing empire boundaries
 * Uses dark style to match the main globe Mapbox mode
 * Empire boundaries match the same color/style as the 3D globe
 * Map zooms to fit empire bounds with 10% buffer
 */

import { useEffect, useRef, useState } from 'react'
import mapboxgl from 'mapbox-gl'
import 'mapbox-gl/dist/mapbox-gl.css'
import { MAPBOX } from '../config/mapboxConstants'
import { getEmpireById } from '../config/empireData'
import { fetchGlobeJson } from '../hooks/globe/globeData'
import { applyDarkTealTheme, setupDarkFog, hexToRgba } from '../utils/mapboxTheme'

interface EmpireMinimapProps {
  empireId: string
  year: number
  empireColor: number // hex color as number (e.g., 0xFF7777) - same as globe
}

/** What could not be loaded. The notice covers the map, which has nothing true to show then. */
const FAILURE_NOTICE = {
  map: 'Map unavailable',
  boundaries: 'Boundaries unavailable',
}

export default function EmpireMinimap({ empireId, year, empireColor }: EmpireMinimapProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  // Set once the map has loaded, so the effects below start with the current year and color
  const [map, setMap] = useState<mapboxgl.Map | null>(null)
  const [failure, setFailure] = useState<keyof typeof FAILURE_NOTICE | null>(MAPBOX.ACCESS_TOKEN ? null : 'map')

  // Get empire file path from config (same source as globe)
  const empire = getEmpireById(empireId)
  const empireFile = empire?.file

  /**
   * Calculate bounding box from GeoJSON and fit map to it with 10% buffer
   */
  const fitMapToBounds = (map: mapboxgl.Map, geojson: any) => {
    if (!geojson.features || geojson.features.length === 0) return

    let minLng = Infinity, minLat = Infinity
    let maxLng = -Infinity, maxLat = -Infinity

    const processCoords = (coords: any): void => {
      if (typeof coords[0] === 'number') {
        // Single coordinate [lng, lat]
        const [lng, lat] = coords as [number, number]
        minLng = Math.min(minLng, lng)
        minLat = Math.min(minLat, lat)
        maxLng = Math.max(maxLng, lng)
        maxLat = Math.max(maxLat, lat)
      } else {
        // Nested array
        for (const c of coords) {
          processCoords(c)
        }
      }
    }

    for (const feature of geojson.features) {
      if (feature.geometry?.coordinates) {
        processCoords(feature.geometry.coordinates)
      }
    }

    if (minLng !== Infinity) {
      // Add 10% buffer to bounds
      const lngSpan = maxLng - minLng
      const latSpan = maxLat - minLat
      const buffer = 0.10 // 10% buffer

      const bufferedMinLng = minLng - lngSpan * buffer
      const bufferedMaxLng = maxLng + lngSpan * buffer
      const bufferedMinLat = Math.max(-85, minLat - latSpan * buffer) // Clamp to valid lat
      const bufferedMaxLat = Math.min(85, maxLat + latSpan * buffer)  // Clamp to valid lat

      map.fitBounds(
        [[bufferedMinLng, bufferedMinLat], [bufferedMaxLng, bufferedMaxLat]],
        { duration: 300, maxZoom: 8 }
      )
    }
  }

  // Initialize Mapbox map
  useEffect(() => {
    if (!containerRef.current || !MAPBOX.ACCESS_TOKEN) return

    mapboxgl.accessToken = MAPBOX.ACCESS_TOKEN

    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: 'mapbox://styles/mapbox/dark-v11',
      projection: 'globe',
      zoom: 2,
      center: [20, 35], // Default to Mediterranean area
      interactive: true,
      // NOTE: Attribution must be visible per Mapbox ToS - do not disable
      attributionControl: true,
      logoPosition: 'bottom-right'
    })

    map.on('load', () => {
      // Apply same theme as main globe
      setupDarkFog(map)
      applyDarkTealTheme(map)

      map.addSource('empire-boundaries', {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] }
      })
      map.addLayer({
        id: 'empire-fill',
        type: 'fill',
        source: 'empire-boundaries',
        paint: { 'fill-opacity': 1 }
      })
      map.addLayer({
        id: 'empire-border',
        type: 'line',
        source: 'empire-boundaries',
        paint: { 'line-width': 2 }
      })

      setMap(map)
    })

    // Same rule as MapboxGlobeService.initialize: before 'style.load', an error
    // without `sourceId` is the style itself, and the map will never load.
    let styleLoaded = false
    map.once('style.load', () => { styleLoaded = true })
    map.on('error', (e: mapboxgl.ErrorEvent) => {
      console.error('[EmpireMinimap] Map error:', e)
      if (!styleLoaded && !('sourceId' in e)) setFailure('map')
    })

    // Enable scroll zoom for user interaction
    map.scrollZoom.enable()
    // Enable drag to pan
    map.dragPan.enable()
    // Enable double-click to zoom
    map.doubleClickZoom.enable()

    // Watch for container resize and update map dimensions
    const resizeObserver = new ResizeObserver(() => {
      map.resize()
    })
    resizeObserver.observe(containerRef.current)

    return () => {
      resizeObserver.disconnect()
      setMap(null)
      map.remove()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Load the boundaries of the current empire and year (same files as the 3D globe).
  // The next request or closing the popup aborts this one, so only the latest answer is drawn.
  useEffect(() => {
    if (!map || !empireFile) return
    const controller = new AbortController()
    const { signal } = controller
    setFailure(null)

    const loadBoundaries = async () => {
      try {
        const geojson = await fetchGlobeJson<GeoJSON.FeatureCollection>(`/data/historical/${empireFile}/${year}.geojson`, signal)
        if (signal.aborted) return
        if (!Array.isArray(geojson.features) || !geojson.features.length) {
          throw new Error('Empire boundaries have no features')
        }
        map.getSource<mapboxgl.GeoJSONSource>('empire-boundaries')!.setData(geojson)
        fitMapToBounds(map, geojson)
      } catch (error) {
        if (signal.aborted) return
        console.warn(`[EmpireMinimap] Failed to load ${empireFile}/${year}.geojson:`, error)
        setFailure('boundaries')
      }
    }
    loadBoundaries()

    return () => controller.abort()
  }, [map, empireFile, year])

  // Paint the layers in the empire's color (15% fill and 90% border, same as globe)
  useEffect(() => {
    if (!map) return
    map.setPaintProperty('empire-fill', 'fill-color', hexToRgba(empireColor, 0.15))
    map.setPaintProperty('empire-border', 'line-color', hexToRgba(empireColor, 0.9))
  }, [map, empireColor])

  return (
    <div className="empire-minimap-container">
      <div ref={containerRef} className="empire-minimap" />
      {failure && <div className="map-no-data" role="alert">{FAILURE_NOTICE[failure]}</div>}
    </div>
  )
}
