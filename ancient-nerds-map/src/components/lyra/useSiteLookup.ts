import { useEffect, useState } from 'react'
import { config } from '../../config'
import { parseApiSites } from '../../data/apiSites'
import { apiDetailToSiteData } from '../../utils/siteApi'
import type { SiteData } from '../../data/sites'

/** Search selections, inline citations and story cards all open the same full record. */
export async function fetchSiteDetail(identifier: string, signal?: AbortSignal): Promise<SiteData> {
  const res = await fetch(`${config.api.baseUrl}/sites/${encodeURIComponent(identifier)}`, { signal })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return apiDetailToSiteData(await res.json())
}

type SiteLookup =
  | { state: 'idle' | 'loading' | 'failed' }
  | { state: 'ready'; sites: SiteData[] }

/** Lyra's sidebar and Radar's merge picker both search the entire catalog.
 *  Clear stale choices as soon as the query changes, before the debounce. */
export function useSiteLookup(query: string, minLength: number, limit: number): SiteLookup {
  const [search, setSearch] = useState<SiteLookup>({ state: 'idle' })
  const term = query.trim()
  useEffect(() => {
    if (term.length < minLength) {
      setSearch({ state: 'idle' })
      return
    }

    const controller = new AbortController()
    setSearch({ state: 'loading' })
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ q: term, limit: String(limit) })
        const res = await fetch(`${config.api.baseUrl}/sites/search?${params}`, { signal: controller.signal })
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const sites = parseApiSites(await res.json())
        if (!controller.signal.aborted) setSearch({ state: 'ready', sites })
      } catch {
        if (!controller.signal.aborted) setSearch({ state: 'failed' })
      }
    }, 300)

    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [term, minLength, limit])
  return search
}
