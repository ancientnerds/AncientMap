import { haversineDistance as haversineKm } from '../utils/geoMath'

export { haversineKm }
export const PROXIMITY_RADIUS_KM = 50

export interface WebcamEntry {
  id: string
  skylineId: string
  name: string
  slug: string
  lat: number
  lon: number
  region: string
  flag: string
  timezone: string
}

let _cache: WebcamEntry[] | null = null

export async function fetchWebcams(): Promise<WebcamEntry[]> {
  if (_cache) return _cache
  const resp = await fetch('/data/webcams.json')
  if (!resp.ok) throw new Error(`Webcam list unavailable: HTTP ${resp.status}`)
  const webcams = await resp.json()
  if (!Array.isArray(webcams)) throw new Error('Invalid webcam list')
  _cache = webcams
  return webcams
}

/** Get webcams near a coordinate, sorted by distance */
export function filterByProximity(
  webcams: WebcamEntry[],
  lat: number,
  lon: number,
  radiusKm: number = PROXIMITY_RADIUS_KM
): (WebcamEntry & { distanceKm: number })[] {
  return webcams
    .map(w => ({ ...w, distanceKm: haversineKm(lat, lon, w.lat, w.lon) }))
    .filter(w => w.distanceKm <= radiusKm)
    .sort((a, b) => a.distanceKm - b.distanceKm)
}

const PROXY_BASE = import.meta.env.DEV ? 'http://localhost:8765' : '/webcam-proxy'

export function getThumbnailUrl(skylineId: string): string {
  return `${PROXY_BASE}/thumb/${skylineId}.jpg`
}

export function getPageUrl(slug: string): string {
  return `https://www.skylinewebcams.com/en/webcam/${slug}.html`
}
