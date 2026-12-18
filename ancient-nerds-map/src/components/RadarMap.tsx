import { useEffect, useMemo, useRef, useState } from 'react'
import mapboxgl from 'mapbox-gl'
import 'mapbox-gl/dist/mapbox-gl.css'
import { MAPBOX } from '../config/mapboxConstants'
import { applyDarkTealTheme, setupDarkFog } from '../utils/mapboxTheme'
import { shouldSweep, sweepIndex, sweptIds } from './radarSweep'

export interface RadarMapItem {
  id: string
  display_name: string
  enrichment_status: string
  enrichment_score: number | null
  country: string | null
  site_type: string | null
  period_name: string | null
  lat: number | null
  lon: number | null
  mention_count: number
  event_kind: 'new_place' | 'new_evidence'
}

interface RadarMapProps {
  items: RadarMapItem[]
  highlightId: string | null
  selectedId: string | null
  scan: boolean
  onHoverItem: (id: string | null) => void
  onPinItem: (id: string) => void
  onViewport: (ids: Set<string>) => void
}

function buildGeoJSON(items: RadarMapItem[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: items.map(it => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [it.lon!, it.lat!] },
      properties: {
        id: it.id, name: it.display_name,
        color: it.event_kind === 'new_place' ? '#58e1ce' : '#f7be68',
      },
    })),
  }
}

const SOURCE = 'radar-sites'
const DOTS = 'radar-dots'
const LINE = 'radar-sweep'
const EMPTY: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] }

function animateSweep(map: mapboxgl.Map, index: ReturnType<typeof sweepIndex>) {
  const ring = map.getSource(LINE) as mapboxgl.GeoJSONSource
  let frame = 0
  let previous = 0
  let angle = 0
  const glows = new Map<string, number>()

  function tick(now: number) {
    frame = requestAnimationFrame(tick)
    if (previous && now - previous < 40) return
    // Do not catch up an entire sweep after tab suspension.
    const delta = previous ? Math.min(150, now - previous) : 0
    previous = now
    const next = angle + delta * 360 / 12000
    const lon = next % 180
    ring.setData({
      type: 'MultiLineString',
      coordinates: [[[lon, -85], [lon, 85]], [[lon - 180, -85], [lon - 180, 85]]],
    } as GeoJSON.MultiLineString)
    for (const id of sweptIds(index, angle, next)) {
      map.setFeatureState({ source: SOURCE, id }, { glow: true })
      glows.set(id, window.setTimeout(() => {
        map.removeFeatureState({ source: SOURCE, id }, 'glow')
        glows.delete(id)
      }, 1200))
    }
    angle = next % 180
  }

  frame = requestAnimationFrame(tick)
  return () => {
    cancelAnimationFrame(frame)
    glows.forEach(timer => clearTimeout(timer))
    if (map.style && map.getSource(SOURCE)) {
      glows.forEach((_, id) => map.removeFeatureState({ source: SOURCE, id }, 'glow'))
      ring.setData(EMPTY)
    }
  }
}

export default function RadarMap({ items, selectedId, highlightId, scan, onHoverItem, onPinItem, onViewport }: RadarMapProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<mapboxgl.Map | null>(null)
  const [failed, setFailed] = useState(!MAPBOX.ACCESS_TOKEN)
  const [visible, setVisible] = useState(true)
  const [hidden, setHidden] = useState(document.hidden)
  const [reduce, setReduce] = useState(() => matchMedia('(prefers-reduced-motion: reduce)').matches)
  const data = useMemo(() => buildGeoJSON(items), [items])
  const index = useMemo(() => sweepIndex(items), [items])
  const callbacks = useRef({ onHoverItem, onPinItem, onViewport })
  callbacks.current = { onHoverItem, onPinItem, onViewport }

  useEffect(() => {
    const node = containerRef.current
    if (!node || !MAPBOX.ACCESS_TOKEN) return
    let m: mapboxgl.Map
    try {
      m = new mapboxgl.Map({
        container: node, accessToken: MAPBOX.ACCESS_TOKEN,
        style: 'mapbox://styles/mapbox/dark-v11', projection: 'globe',
        zoom: 1.1, center: [20, 25], logoPosition: 'bottom-right',
      })
    } catch { setFailed(true); return }
    const media = matchMedia('(prefers-reduced-motion: reduce)')
    const updateMotion = () => setReduce(media.matches)
    const updateHidden = () => setHidden(document.hidden)
    const resize = new ResizeObserver(() => { if (node.clientWidth && node.clientHeight) m.resize() })
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting))
    observer.observe(node)
    resize.observe(node)
    media.addEventListener('change', updateMotion)
    document.addEventListener('visibilitychange', updateHidden)
    let tooltip: mapboxgl.Popup | undefined
    let active: string | null = null
    const timer = window.setTimeout(() => setFailed(true), 15000)
    m.on('load', () => {
      clearTimeout(timer)
      setFailed(false)
      setupDarkFog(m)
      applyDarkTealTheme(m)
      m.addSource(SOURCE, { type: 'geojson', data: EMPTY, promoteId: 'id' })
      m.addSource(LINE, { type: 'geojson', data: EMPTY })
      m.addLayer({
        id: LINE, type: 'line', source: LINE,
        paint: { 'line-color': '#67e2d3', 'line-opacity': 0.6, 'line-width': 1.5 },
      })
      const bright: mapboxgl.ExpressionSpecification = ['any',
        ['boolean', ['feature-state', 'active'], false], ['boolean', ['feature-state', 'glow'], false]]
      m.addLayer({
        id: 'radar-glow', type: 'circle', source: SOURCE,
        paint: { 'circle-radius': ['case', bright, 16, 0], 'circle-color': ['get', 'color'],
          'circle-opacity': 0.5, 'circle-blur': 1 },
      })
      m.addLayer({
        id: DOTS, type: 'circle', source: SOURCE,
        paint: { 'circle-radius': ['case', bright, 7, 4], 'circle-color': ['get', 'color'],
          'circle-stroke-width': ['case', ['boolean', ['feature-state', 'active'], false], 2, 0.8],
          'circle-stroke-color': ['case', ['boolean', ['feature-state', 'active'], false], '#fff', '#08171b'] },
      })
      m.on('mousemove', DOTS, e => {
        const feature = e.features?.[0]
        const id = feature?.properties?.id
        if (!id || id === active || !feature) return
        active = id
        callbacks.current.onHoverItem(id)
        m.getCanvas().style.cursor = 'pointer'
        tooltip?.remove()
        tooltip = new mapboxgl.Popup({ closeButton: false, closeOnClick: false, offset: 12, className: 'radar-dot-tooltip' })
          .setLngLat((feature.geometry as GeoJSON.Point).coordinates as [number, number])
          .setText(feature.properties?.name || '').addTo(m)
      })
      m.on('mouseleave', DOTS, () => {
        active = null
        callbacks.current.onHoverItem(null)
        m.getCanvas().style.cursor = ''
        tooltip?.remove()
      })
      m.on('click', DOTS, e => {
        const id = e.features?.[0]?.properties?.id
        if (id) callbacks.current.onPinItem(id)
      })
      setMap(m)
    })
    return () => {
      clearTimeout(timer)
      media.removeEventListener('change', updateMotion)
      document.removeEventListener('visibilitychange', updateHidden)
      resize.disconnect()
      observer.disconnect()
      tooltip?.remove()
      m.remove()
    }
  }, [])

  useEffect(() => {
    if (!map) return
    const source = map.getSource(SOURCE) as mapboxgl.GeoJSONSource
    source.setData(data)
    // The scan line mutates its own source, so never wait for the whole map to go idle.
    let pending = true
    const invalidate = () => { pending = true }
    const report = () => {
      if (!pending || !map.getContainer().clientWidth || !map.isSourceLoaded(SOURCE)) return
      pending = false
      const points = map.queryRenderedFeatures({ layers: [DOTS] })
      callbacks.current.onViewport(new Set(points.map(point => point.properties?.id as string)))
    }
    const loaded = (e: mapboxgl.MapSourceDataEvent) => { if (e.sourceId === SOURCE) invalidate() }
    map.on('sourcedata', loaded)
    map.on('moveend', invalidate)
    map.on('render', report)
    return () => {
      map.off('sourcedata', loaded)
      map.off('moveend', invalidate)
      map.off('render', report)
    }
  }, [map, data])

  useEffect(() => {
    if (!map || !selectedId) return
    const item = items.find(row => row.id === selectedId)
    if (item) {
      // Keep the selected point in the uncovered area beside the desktop detail pane.
      const width = map.getContainer().clientWidth
      const offset = !matchMedia('(max-width: 768px)').matches && width > 520 ? -195 : 0
      map.easeTo({ center: [item.lon!, item.lat!], offset: [offset, 0], duration: reduce ? 0 : 450 })
    }
  }, [map, selectedId, items, reduce])

  useEffect(() => {
    const id = highlightId ?? selectedId
    if (!map || !id) return
    map.setFeatureState({ source: SOURCE, id }, { active: true })
    return () => {
      if (map.style && map.getSource(SOURCE)) map.removeFeatureState({ source: SOURCE, id }, 'active')
    }
  }, [map, highlightId, selectedId])

  useEffect(() => {
    if (!map || !index.length || !shouldSweep(scan, reduce, hidden, visible)) return
    return animateSweep(map, index)
  }, [map, scan, reduce, hidden, visible, index])

  return (
    <div className="radar-map-container">
      <div ref={containerRef} style={{ width: '100%', height: '100%' }} />
      {failed && <p className="radar-map-unavailable">Map unavailable. Explore the results in the list.</p>}
      <div className="radar-map-legend">
        <span className="rd-place">● New place</span> <span className="rd-evidence">● New evidence</span>
      </div>
    </div>
  )
}
