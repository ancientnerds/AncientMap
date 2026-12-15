import { useState, useRef, useEffect } from 'react'
import type { HeroHeaderProps, AlternateSource } from '../types'
import { MetadataBadge } from '../../metadata'
import LazyImage from '../../LazyImage'
import { useSiteInteractions } from '../../../hooks/useSiteInteractions'
import { HERO_SIZES } from '../../../utils/heroSrcSet'
import './HeroHeader.css'

export function HeroHeader({
  title,
  sourceId,
  country,
  heroImageSrc,
  heroImageSrcSet,
  isLoadingImages = false,
  isSettingHero = false,
  sourceInfo,
  sourceName,
  sourceColor,
  sourceUrl,
  category,
  period,
  catColor,
  periodColor,
  titleCopied,
  onTitleCopy,
  onTitleBarMouseDown,
  onTitleBarDoubleClick,
  isStandalone = false,
  windowState = 'normal',
  isEmpireMode = false,
  alternateSources,
  activeSiteId,
  siteId,
  onSourceSelect,
  onAskLyra,
  onShareSite,
  siteShareSuccess = false
}: HeroHeaderProps) {
  const curated = sourceId === 'ancient_nerds'
  const { likeCount, liked, bookmarked, toggleLike, toggleBookmark, local, busy, notice } = useSiteInteractions(
    !isEmpireMode ? siteId : undefined,
    curated ? { title, country } : undefined,
  )
  const bookmarkLabel = local
    ? bookmarked ? 'Remove bookmark from this device' : 'Save bookmark on this device'
    : bookmarked ? 'Remove account bookmark' : 'Bookmark this site in your account'

  // For empires, we don't show category/period badges
  const showBadges = !isEmpireMode && category && period

  const hasAlternates = (alternateSources?.length ?? 0) > 0

  // Dropdown state
  const [dropdownOpen, setDropdownOpen] = useState(false)
  const dropdownRef = useRef<HTMLDivElement>(null)

  // Close dropdown on click outside
  useEffect(() => {
    if (!dropdownOpen) return
    const handleClick = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setDropdownOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [dropdownOpen])

  const handleSourceClick = (alt: AlternateSource) => {
    if (alt.id === activeSiteId) {
      onSourceSelect?.(null)
    } else {
      onSourceSelect?.(alt)
    }
    setDropdownOpen(false)
  }

  // Render the source badge (existing or with chevron)
  const renderSourceBadge = () => {
    const badge = sourceInfo?.url ? (
      <a
        href={sourceInfo.url}
        target="_blank"
        rel="noopener noreferrer"
        className="popup-source clickable"
        style={{ borderColor: sourceColor, color: sourceColor }}
        title={`Visit ${sourceInfo.name}`}
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
          <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z"/>
        </svg>
        {sourceInfo.name}
        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="external-icon">
          <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
          <polyline points="15 3 21 3 21 9"></polyline>
          <line x1="10" y1="14" x2="21" y2="3"></line>
        </svg>
      </a>
    ) : sourceName ? (
      <div className="popup-source" style={{ borderColor: sourceColor, color: sourceColor }}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
          <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z"/>
        </svg>
        {sourceName}
      </div>
    ) : null

    if (!badge) return null

    if (!hasAlternates) return badge

    return (
      <div className="source-switcher-wrap" ref={dropdownRef}>
        <div
          className={`popup-source clickable source-switcher-trigger ${dropdownOpen ? 'open' : ''}`}
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            e.stopPropagation()
            e.preventDefault()
            setDropdownOpen(!dropdownOpen)
          }}
          style={{ borderColor: sourceColor, color: sourceColor }}
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
            <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z"/>
          </svg>
          {sourceInfo?.name || sourceName}
          <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" className="source-switcher-chevron">
            <polyline points="6 9 12 15 18 9"></polyline>
          </svg>
        </div>

        {dropdownOpen && (
          <div className="source-switcher-dropdown" onMouseDown={(e) => e.stopPropagation()}>
            {alternateSources!.map((alt) => (
              <button
                key={alt.id}
                className={`source-switcher-item ${alt.id === activeSiteId ? 'active' : ''}`}
                onClick={(e) => {
                  e.stopPropagation()
                  handleSourceClick(alt)
                }}
              >
                <span
                  className="source-switcher-dot"
                  style={{ background: alt.sourceColor }}
                />
                <span className="source-switcher-name">{alt.sourceName}</span>
                {alt.sourceUrl && (
                  <a
                    href={alt.sourceUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="source-switcher-link"
                    onClick={(e) => e.stopPropagation()}
                    title="Open source"
                  >
                    <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
                      <polyline points="15 3 21 3 21 9"></polyline>
                      <line x1="10" y1="14" x2="21" y2="3"></line>
                    </svg>
                  </a>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    )
  }

  return (
    <div
      className="popup-hero-header"
      onMouseDown={!isStandalone ? onTitleBarMouseDown : undefined}
      onDoubleClick={!isStandalone ? onTitleBarDoubleClick : undefined}
      style={{ cursor: !isStandalone && windowState !== 'maximized' ? 'move' : undefined }}
    >
      {heroImageSrc ? (
        <LazyImage
          overlay
          src={heroImageSrc}
          {...(heroImageSrcSet ? { srcSet: heroImageSrcSet, sizes: HERO_SIZES } : {})}
          alt={title}
          className="popup-hero-bg"
          draggable={false}
          onError={(e) => { e.currentTarget.style.display = 'none' }}
        />
      ) : null}
      {isSettingHero && (
        <div className="popup-hero-loading" style={{ background: 'rgba(0,0,0,0.5)' }}>
          <div className="map-loading-spinner" />
        </div>
      )}
      {!heroImageSrc && isLoadingImages ? (
        <div className="popup-hero-loading">
          <div className="popup-hero-shimmer" />
        </div>
      ) : null}
      <div className="popup-hero-vignette" />
      <div className="popup-hero-content">
        <div className="popup-title-row">
          {/* Auf /sites/{country}/{slug} IST dieses Popup die Seite, also
              gehört ihm die h1. Der SSR-Record bringt eine mit, aber auf
              mount ersetzt das Popup ihn — gemessen 2026-08-21: danach hatte
              die Seite null h1, und Googlebot rendert JS. Auf dem Globus
              (isStandalone=false) bleibt es eine h2: dort ist das Popup ein
              Fenster über der Karte, nicht die Seite. */}
          {(() => {
            const Heading = isStandalone ? 'h1' : 'h2'
            return (
              <Heading
                className="popup-title-overlay"
                style={{
                  fontSize: title.length > 50 ? '14px' : title.length > 40 ? '16px' : title.length > 30 ? '18px' : '22px'
                }}
              >{title}</Heading>
            )
          })()}
          <button
            className={`title-action-btn ${titleCopied ? 'copied' : ''}`}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              e.stopPropagation()
              onTitleCopy()
            }}
            title="Copy name"
          >
            {titleCopied ? (
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="20 6 9 17 4 12"></polyline>
              </svg>
            ) : (
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
              </svg>
            )}
          </button>
        </div>

        <div className="source-badge-row">
          {renderSourceBadge()}
          {sourceUrl && (
            <a
              href={sourceUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="source-link-btn"
              style={{ color: sourceColor }}
              title={`View on source site`}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => e.stopPropagation()}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
                <polyline points="15 3 21 3 21 9"></polyline>
                <line x1="10" y1="14" x2="21" y2="3"></line>
              </svg>
            </a>
          )}
        </div>

        {showBadges && (
          <div className="meta-badges">
            <MetadataBadge label={category!} color={catColor!} size="lg" />
            <MetadataBadge label={period!} color={periodColor!} size="lg" />
          </div>
        )}
      </div>

      <div className="hero-actions" onMouseDown={(e) => e.stopPropagation()}>
        {!isEmpireMode && siteId && (
          <>
            {onShareSite && (
              <button
                className={`hero-action-btn hero-share-btn ${siteShareSuccess ? 'active' : ''}`}
                onClick={(e) => { e.stopPropagation(); onShareSite() }}
                title="Share this site"
              >
                {siteShareSuccess ? (
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                ) : (
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <circle cx="18" cy="5" r="3" />
                    <circle cx="6" cy="12" r="3" />
                    <circle cx="18" cy="19" r="3" />
                    <line x1="8.59" y1="13.51" x2="15.42" y2="17.49" />
                    <line x1="15.41" y1="6.51" x2="8.59" y2="10.49" />
                  </svg>
                )}
              </button>
            )}
            <button
              className={`hero-action-btn hero-like-btn ${liked ? 'active' : ''}`}
              disabled={busy}
              aria-pressed={liked}
              aria-label={liked ? 'Unlike this site' : local ? 'Sign in to like this site' : 'Like this site'}
              onClick={(e) => { e.stopPropagation(); toggleLike() }}
              title={liked ? 'Unlike this site' : 'Like this site'}
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill={liked ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2">
                <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z" />
              </svg>
              {likeCount > 0 && <span className="hero-like-count">{likeCount}</span>}
            </button>
            {curated && <button
              className={`hero-action-btn hero-bookmark-btn ${bookmarked ? 'active' : ''}`}
              onClick={(e) => { e.stopPropagation(); toggleBookmark() }}
              title={bookmarkLabel}
              aria-label={bookmarkLabel}
              aria-pressed={bookmarked}
              disabled={busy}
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill={bookmarked ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2">
                <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
              </svg>
            </button>}
            {notice && (
              <span className="hero-interaction-notice" role={notice.error ? 'alert' : 'status'}>
                {notice.message}
              </span>
            )}
          </>
        )}
        {onAskLyra && (
          <button
            className="hero-ask-lyra"
            onClick={(e) => { e.stopPropagation(); onAskLyra() }}
            onMouseDown={(e) => e.stopPropagation()}
            title="Ask Lyra about this site"
          >
            <img src="/lyra.webp" alt="Lyra" />
            <span className="hero-ask-lyra-label">Ask Lyra</span>
          </button>
        )}
      </div>
    </div>
  )
}
