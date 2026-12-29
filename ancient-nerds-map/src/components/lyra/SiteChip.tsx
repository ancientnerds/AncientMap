import { useState, useRef, useCallback, useEffect } from 'react'
import { SiteCard } from '../SiteCard'
import { fetchSiteDetail } from './useSiteLookup'
import type { SiteData } from '../../data/sites'

interface SiteChipProps {
  siteId: string
  children: React.ReactNode
  onOpenPopup: (site: SiteData) => void
  onFlyTo?: (coords: [number, number]) => void
  onHighlight?: (ids: string[]) => void
}

const siteCache = new Map<string, SiteData>()

/** Everything a chip loads belongs to one site. A link that changes its site starts over. */
export default function SiteChip(props: SiteChipProps) {
  return <Chip key={props.siteId} {...props} />
}

function Chip({ siteId, children, onOpenPopup, onFlyTo, onHighlight }: SiteChipProps) {
  const [preview, setPreview] = useState<SiteData | null>(null)
  const [showPreview, setShowPreview] = useState(false)
  const [detailError, setDetailError] = useState(false)
  const hoverTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const leaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // A late answer opens the preview only while the pointer still rests on the link.
  const hovering = useRef(false)
  const chipRef = useRef<HTMLSpanElement>(null)

  useEffect(() => () => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current)
    if (leaveTimer.current) clearTimeout(leaveTimer.current)
  }, [])

  const fetchSite = useCallback(async (): Promise<SiteData | null> => {
    const cached = siteCache.get(siteId)
    if (cached) return cached
    try {
      const site = await fetchSiteDetail(siteId)
      siteCache.set(siteId, site)
      return site
    } catch {
      return null
    }
  }, [siteId])

  const handleMouseEnter = useCallback(() => {
    if (leaveTimer.current) { clearTimeout(leaveTimer.current); leaveTimer.current = null }
    hovering.current = true
    hoverTimer.current = setTimeout(async () => {
      const site = await fetchSite()
      if (site && hovering.current) { setPreview(site); setShowPreview(true) }
    }, 300)
  }, [fetchSite])

  const handleMouseLeave = useCallback(() => {
    hovering.current = false
    if (hoverTimer.current) { clearTimeout(hoverTimer.current); hoverTimer.current = null }
    leaveTimer.current = setTimeout(() => setShowPreview(false), 200)
  }, [])

  const handlePreviewEnter = useCallback(() => {
    if (leaveTimer.current) { clearTimeout(leaveTimer.current); leaveTimer.current = null }
  }, [])

  const handlePreviewLeave = useCallback(() => {
    leaveTimer.current = setTimeout(() => setShowPreview(false), 200)
  }, [])

  const handleClick = useCallback(async () => {
    setDetailError(false)
    const site = await fetchSite()
    if (!site) {
      setDetailError(true)
      return
    }
    onOpenPopup(site)
    if (onFlyTo && site.coordinates) {
      onHighlight?.([siteId])
      onFlyTo(site.coordinates)
    }
  }, [fetchSite, onOpenPopup, onFlyTo, onHighlight, siteId])

  return (
    <span className="lyra-site-chip-wrap" ref={chipRef}>
      <button
        className="lyra-site-chip"
        onClick={handleClick}
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
      >
        <span className="lyra-site-chip-dot" />
        {children}
      </button>
      {detailError && <span role="alert">Could not load this site. Try again.</span>}
      {showPreview && preview && (
        <div
          className="lyra-site-preview"
          onMouseEnter={handlePreviewEnter}
          onMouseLeave={handlePreviewLeave}
        >
          <SiteCard
            site={preview}
            onClick={handleClick}
          />
        </div>
      )}
    </span>
  )
}
