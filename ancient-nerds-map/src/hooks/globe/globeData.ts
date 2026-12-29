import { config } from '../../config'
import { offlineFetch } from '../../services/OfflineFetch'
import { apiDetailToSiteData, type ApiSiteDetail } from '../../utils/siteApi'

type TimelineDates = { startYear: number; endYear: number; defaultYear: number }
export type TimelineMetadata = Map<string, TimelineDates>

export async function fetchGlobeJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await offlineFetch(url, { signal })
  if (signal?.aborted) throw signal.reason
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

export async function loadGlobeSite(siteId: string) {
  const detail = await fetchGlobeJson<ApiSiteDetail & { error?: string }>(`${config.api.baseUrl}/sites/${siteId}`)
  if (!detail?.id || detail.error) throw new Error('Missing site details')
  return apiDetailToSiteData(detail)
}

export async function loadEmpireTimeline(signal?: AbortSignal): Promise<TimelineMetadata> {
  const data = await fetchGlobeJson<{ empires: Record<string, Array<TimelineDates & { id: string }>> }>(
    '/data/historical/metadata.json', signal,
  )
  const map: TimelineMetadata = new Map()
  for (const empires of Object.values(data.empires)) {
    for (const { id, startYear, endYear, defaultYear } of empires) {
      if (!id || ![startYear, endYear, defaultYear].every(Number.isFinite)) {
        throw new Error('Incomplete empire timeline dates')
      }
      map.set(id, { startYear, endYear, defaultYear })
    }
  }
  return map
}
