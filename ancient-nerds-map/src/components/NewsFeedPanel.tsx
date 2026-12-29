/**
 * NewsFeedPanel - Collapsible glass panel showing Lyra news feed items.
 * Docked on the right side of the globe view.
 */

import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import { createPortal } from 'react-dom'
import { pipelineStatusLabel, usePipelineStatus } from './nerv/usePipelineStatus'
import { useNewsFeed } from './news/useNewsFeed'
import AiNoticeBanner from './layout/AiNoticeBanner'
import NewsCard, { newsItemToCardProps } from './news/NewsCard'
import './news/news-cards.css'

const LyraProfileModal = lazy(() => import('./LyraProfileModal'))

interface Props {
  onClose: () => void
  onSiteHover?: (siteId: string | null) => void
  onSiteClick?: (siteName: string, lat: number, lon: number) => void
}

export default function NewsFeedPanel({ onClose, onSiteHover, onSiteClick }: Props) {
  const { items, page, hasMore, totalCount, loading, error, fetchPage, headlinesOnly, toggleHeadlines, sourceError } = useNewsFeed(20)
  const [showLyraProfile, setShowLyraProfile] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    document.body.classList.add('news-feed-open')
    return () => { document.body.classList.remove('news-feed-open') }
  }, [])

  const { data: pipelineData, error: pipelineError } = usePipelineStatus('news')
  const status = pipelineStatusLabel(pipelineData, pipelineError)

  return (
    <div className="news-feed-panel">
      <div className="news-feed-header">
        <div className="news-feed-title">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M19 20H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v1"></path>
            <path d="M18 14v4h4"></path>
            <circle cx="18" cy="18" r="4"></circle>
          </svg>
          <span>Stories</span>
          {totalCount != null && totalCount > 0 && <span className="news-feed-badge">{totalCount}</span>}
        </div>
        <div className={`news-feed-live${status === 'LIVE' ? '' : ' offline'}`}>
          <span className="news-feed-live-dot" />
          <span className="news-feed-live-text">{status}</span>
        </div>
        <div className="news-feed-actions">
          <button
            className={`news-feed-btn${headlinesOnly ? ' active' : ''}`}
            onClick={toggleHeadlines}
            title={headlinesOnly ? 'Show full cards' : 'Headlines only'}
            aria-label="Toggle headlines only"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <line x1="3" y1="6" x2="21" y2="6" />
              <line x1="3" y1="12" x2="21" y2="12" />
              <line x1="3" y1="18" x2="21" y2="18" />
            </svg>
          </button>
          <button className="news-feed-btn" onClick={onClose} title="Close" aria-label="Close stories">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
        </div>
      </div>

      {/* Lyra intro */}
      <div className="news-feed-lyra">
        <img
          src="/lyra.webp"
          alt="Lyra"
          className="news-feed-lyra-avatar lyra-avatar-clickable"
          onClick={() => setShowLyraProfile(true)}
        />
        <div className="news-feed-lyra-bubble">
          I watch every archaeology channel so you don't have to. Never miss a discovery!
        </div>
      </div>

      {/* Open in new tab button */}
      <a
        className="news-feed-open-tab"
        href="/news.html"
        target="_blank"
        rel="noopener noreferrer"
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
          <polyline points="15 3 21 3 21 9"></polyline>
          <line x1="10" y1="14" x2="21" y2="3"></line>
        </svg>
        Open full stories page
      </a>

      {/* Content */}
      <div className="news-feed-content" ref={scrollRef}>
        {/* AI disclosure */}
        <AiNoticeBanner />
        {sourceError && <div role="alert">Site source names unavailable.</div>}
        {error && (
          <div className="news-feed-error">
            {error}
            <button onClick={() => fetchPage(1)}>Retry</button>
          </div>
        )}

        {!error && items.length === 0 && !loading && (
          <div className="news-feed-empty">No news items yet</div>
        )}

        {items.map(item => (
          <NewsCard
            key={item.id}
            {...newsItemToCardProps(item)}
            size="sm"
            headlinesOnly={headlinesOnly}
            onSiteLoaded={(site) => onSiteClick?.(site.title, site.coordinates[1], site.coordinates[0])}
            onSiteHover={(hovering) => onSiteHover?.(hovering && item.site_id ? item.site_id : null)}
          />
        ))}

        {loading && (
          <div className="news-feed-loading">Loading...</div>
        )}

        {hasMore && page != null && !loading && (
          <button className="news-feed-load-more" onClick={(e) => { e.stopPropagation(); fetchPage(page + 1) }}>
            Load more
          </button>
        )}
      </div>

      {showLyraProfile && createPortal(
        <Suspense fallback={null}>
          <LyraProfileModal onClose={() => setShowLyraProfile(false)} />
        </Suspense>,
        document.body
      )}
    </div>
  )
}
