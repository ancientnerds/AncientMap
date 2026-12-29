import { useState, useEffect } from 'react'
import { config } from '../../config'
import { resolvePeriod } from '../../data/sites'
import type { SiteData } from '../../data/sites'
import type { AlternateSource } from './types'

export function alternateToSiteData(alt: AlternateSource): SiteData {
  return {
    id: alt.id,
    title: alt.name,
    location: alt.country || '',
    category: alt.siteType || '',
    period: resolvePeriod(alt.periodName, alt.periodStart),
    periodStart: alt.periodStart,
    description: alt.description || '',
    image: alt.thumbnailUrl,
    sourceUrl: alt.sourceUrl,
    sourceId: alt.sourceId,
    coordinates: [alt.lon, alt.lat],
  }
}

export function useAlternateSources(site: SiteData | undefined): {
  alternates: AlternateSource[]
  isLoading: boolean
} {
  const siteId = site?.id
  const [result, setResult] = useState<{ siteId: string; alternates: AlternateSource[] | null }>()

  useEffect(() => {
    if (!siteId) return
    const controller = new AbortController()
    fetch(`${config.api.baseUrl}/sites/${siteId}/alternates`, { signal: controller.signal })
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json()
      })
      .then(data => {
        if (controller.signal.aborted) return
        if (!Array.isArray(data.alternates)) throw new Error('Missing alternate sources')
        setResult({ siteId, alternates: data.alternates })
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          console.warn('Failed to fetch alternate sources:', err)
          setResult({ siteId, alternates: null })
        }
      })

    return () => controller.abort()
  }, [siteId])

  const current = result?.siteId === siteId ? result : undefined
  return { alternates: current?.alternates ?? [], isLoading: !!siteId && !current }
}
