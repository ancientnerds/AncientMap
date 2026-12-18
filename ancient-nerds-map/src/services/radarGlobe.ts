import type { Site } from '../types/data'
import { config } from '../config'

const preference = 'ancient-nerds.radar.enabled'
const lastCheck = 'ancient-nerds.radar.checked'
const base = config.api.baseUrl + '/radar'
export const refreshed = 'radar-publications-changed'

function read(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}
function write(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* private browsing */ }
}
export function rememberRadar(enabled: boolean) {
  write(preference, String(enabled))
}
export function radarDefaults(ids: string[]) {
  const others = ids.filter(id => id !== 'lyra')
  return read(preference) === 'false' ? others : [...others, 'lyra']
}

interface Publication {
  id: string
  name: string
  lat: number | null
  lon: number | null
  source_id: string
  published_at: string | null
  country?: string
  aliases?: string[]
  site_type?: string
  period_name?: string
  period_start?: number
  period_end?: number
  description?: string
  thumbnail_url?: string
  source_url?: string
}
export function radarSites(rows: Publication[]): Site[] {
  const sites = new Map<string, Site>()
  for (const r of rows) {
    if (!r.id || !r.published_at || r.source_id !== 'lyra' || r.lat == null || r.lon == null ||
        !Number.isFinite(r.lat) || Math.abs(r.lat) > 90 || !Number.isFinite(r.lon) || Math.abs(r.lon) > 180) continue
    sites.set(r.id, {
      id: r.id, name: r.name, lat: r.lat, lon: r.lon, sourceId: 'lyra', type: r.site_type,
      location: r.country, periodStart: r.period_start, periodEnd: r.period_end, period: r.period_name,
      sourceUrl: r.source_url, image: r.thumbnail_url, description: r.description, altNames: r.aliases,
    })
  }
  return [...sites.values()]
}

// An in-flight request may return after going offline, changing filters or leaving the page.
export function watchRadar(apply: (sites: Site[]) => void, stale: (checked: string | null) => void, get = fetch) {
  let revision = ''
  let enabled = true
  let active: AbortController | undefined
  function offline() {
    active?.abort()
    stale(read(lastCheck) || '')
  }
  async function refresh() {
    active?.abort()
    if (document.hidden) return
    if (!navigator.onLine) { offline(); return }
    const controller = active = new AbortController()
    const { signal } = controller
    const timeout = setTimeout(() => { if (!signal.aborted) offline() }, 25_000)
    async function readPublic(path: string) {
      const result = await get(base + path, { signal, cache: 'no-store' })
      if (!result.ok) throw new Error('Radar unavailable')
      return result.json()
    }
    try {
      const state = revision ? await readPublic('/revision') : null
      if (signal.aborted) return
      if (state?.globe_enabled === false) {
        if (enabled) apply([])
        enabled = false
        revision = state.revision
      } else if (!enabled || !revision || state?.revision !== revision) {
        const payload = await readPublic('/globe')
        if (signal.aborted) return
        if (!payload.revision || !Array.isArray(payload.sites) ||
            (revision && BigInt(payload.revision) < BigInt(revision))) throw new Error('Invalid snapshot')
        enabled = payload.globe_enabled !== false
        apply(enabled ? radarSites(payload.sites) : [])
        revision = payload.revision
        window.dispatchEvent(new Event(refreshed))
      }
      write(lastCheck, new Date().toISOString())
      stale(null)
    } catch {
      if (!signal.aborted) stale(read(lastCheck) || '')
    } finally {
      clearTimeout(timeout)
    }
  }
  const timer = window.setInterval(refresh, 120_000)
  document.addEventListener('visibilitychange', refresh)
  window.addEventListener('online', refresh)
  window.addEventListener('offline', offline)
  void refresh()
  return () => {
    active?.abort()
    clearInterval(timer)
    document.removeEventListener('visibilitychange', refresh)
    window.removeEventListener('online', refresh)
    window.removeEventListener('offline', offline)
  }
}
