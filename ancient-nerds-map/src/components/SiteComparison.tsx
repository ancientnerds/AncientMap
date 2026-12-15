import { useEffect, useRef, useState } from 'react'
import { track } from '../analytics'
import { globeUrlForSite } from '../constants/brand'
import type { SiteRoute } from '../types/anRoute'
import { haversineDistance } from '../utils/geoMath'
import './site-comparison.css'

type Place = Pick<SiteRoute, 'id' | 'name' | 'country' | 'period_name' | 'site_type' | 'lat' | 'lon' | 'source_url'>

function reference(url: string | null): URL | null {
  if (!url) return null
  try {
    const link = new URL(url)
    return ['https:', 'http:'].includes(link.protocol) && !link.username && !link.password ? link : null
  } catch {
    return null
  }
}

function PlaceColumn({ place, source, href }: { place: Place; source: URL; href?: string }) {
  return (
    <div className="site-comparison-place">
      <span>{place.country}</span>
      <strong>{href ? (
        <a href={href} onClick={() => track('comparison_follow', { site: place.id })}>{place.name}</a>
      ) : place.name}</strong>
      <span>{place.site_type}</span>
      <span>{place.period_name?.replace(/^<\s*/, 'before ') || 'Period unknown'}</span>
      <a href={source.href} target="_blank" rel="noopener noreferrer"
        aria-label={`Read source for ${place.name} on ${source.hostname}`}
        onClick={() => track('comparison_source', { site: place.id })}>
        Source · {source.hostname.replace(/^www\./, '')} ↗
      </a>
      <a href={globeUrlForSite(place.id)} aria-label={`Show ${place.name} on the globe`}>Show on globe</a>
    </div>
  )
}

export default function SiteComparison({ site }: { site: Place & Pick<SiteRoute, 'comparison'> }) {
  const other = site.comparison
  const first = reference(site.source_url)
  const second = reference(other?.source_url ?? null)
  const ref = useRef<HTMLDetailsElement>(null)
  const [status, setStatus] = useState('')
  const anchor = other && `compare-${other.id}`
  useEffect(() => {
    const panel = ref.current
    if (!panel) return
    track('comparison_available', { site: site.id })
    const restore = () => {
      if (location.hash === '#' + anchor && !panel.open) {
        panel.open = true
        track('comparison_restore', { site: site.id })
      }
    }
    restore()
    window.addEventListener('hashchange', restore)
    const observer = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) {
        track('comparison_seen', { site: site.id })
        observer?.disconnect()
      }
    })
    observer?.observe(panel)
    return () => {
      window.removeEventListener('hashchange', restore)
      observer?.disconnect()
    }
  }, [site.id, anchor])
  if (!first || !second || !other) return null

  const distance = site.lat !== null && site.lon !== null && other.lat !== null && other.lon !== null
    ? haversineDistance(site.lat, site.lon, other.lat, other.lon) : null
  const copy = async () => {
    const link = location.origin + location.pathname + '#' + anchor
    try {
      await navigator.clipboard.writeText(link)
      setStatus('Link copied')
      track('comparison_copy', { site: site.id })
    } catch {
      setStatus(`Copy this link manually — ${link}`)
    }
  }
  return (
    <details className="site-comparison" id={anchor} ref={ref}>
      <summary onClick={() => {
        if (!ref.current?.open) track('comparison_open', { site: site.id, other: other.id })
        setStatus('')
      }}>
        <span>Compare with {other.name}</span>
        <strong>{other.question}</strong>
      </summary>
      <div className="site-comparison-grid">
        <PlaceColumn place={site} source={first} />
        <PlaceColumn place={other} source={second} href={other.path} />
      </div>
      <p>
        {distance !== null && Number.isFinite(distance) && (
          <strong>{distance < 1 ? 'Under 1' : `About ${Math.round(distance).toLocaleString('en-US')}`} km apart. </strong>
        )}
        Periods are broad catalogue ranges. Sites in the same range may have been used centuries apart.
      </p>
      <button type="button" onClick={copy}>Copy comparison link</button>
      <span role="status">{status}</span>
    </details>
  )
}
