import { Vector3, type PerspectiveCamera } from 'three'
import type { SiteData } from '../data/sites'
import type { RadarMapItem } from './RadarMap'

export type RadarPosition = { x: number; y: number }

// Only the public, filtered Radar result is an input. Do not mix in DataStore,
// downloaded catalogue layers or the main globe's saved source preferences.
export function radarSites(items: RadarMapItem[]): SiteData[] {
  const sites: SiteData[] = []
  for (const item of items) {
    const { lon, lat } = item
    if (item.location_conflict || lon == null || lat == null || !Number.isFinite(lon) ||
        !Number.isFinite(lat) || Math.abs(lon) > 180 || Math.abs(lat) > 90) continue
    sites.push({
      id: item.id, title: item.display_name, coordinates: [lon, lat],
      sourceId: item.event_kind, location: item.country ?? '', category: item.site_type ?? '',
      period: item.period_name ?? '', description: '',
    })
  }
  return sites
}

// Match the shared dot shader's horizon. A point on the far side must never
// win a tap or turn up in "In map view only", even on a translucent globe.
export function projectRadarSites(
  sites: SiteData[], positions: Float32Array, camera: PerspectiveCamera, width: number, height: number,
) {
  const projected = new Map<string, RadarPosition>()
  const p = new Vector3()
  for (let i = 0; i < sites.length; i++) {
    p.fromArray(positions, i * 3)
    if (p.dot(camera.position) <= p.length()) continue
    p.project(camera)
    if (Math.abs(p.x) > 1 || Math.abs(p.y) > 1 || Math.abs(p.z) > 1) continue
    projected.set(sites[i].id, { x: (1 + p.x) * width / 2, y: (1 - p.y) * height / 2 })
  }
  return projected
}

export function nearestRadarSite(points: Map<string, RadarPosition>, x: number, y: number, radius: number) {
  let nearest: string | null = null
  let best = radius * radius
  for (const [id, point] of points) {
    const d = (point.x - x) ** 2 + (point.y - y) ** 2
    if (d < best) {
      nearest = id
      best = d
    }
  }
  return nearest
}
