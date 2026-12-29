import { GalleryGrid } from './GalleryGrid'
import { WebcamGallery } from './WebcamGallery'
import { SourceFavicon } from './galleryUtils'
import LazyImage from '../../LazyImage'
import NewsCard, { storyHrefFor } from '../../news/NewsCard'
import type { GalleryContentProps } from '../types'

// Text item structure (from unified connectors or legacy)
interface TextItem {
  sourceUrl?: string
  url?: string
  title: string
  author?: string
  creator?: string
  date?: string
  museum?: string
  coverUrl?: string
  thumbnail_url?: string
}

export function GalleryContent(props: GalleryContentProps) {
  const { activeTab, tabStatus, items, storiesItems, referenceItems, isOffline } = props
  const failed = !isOffline && tabStatus[activeTab] === 'failed'
  if (!failed) return <GalleryItems {...props} />

  const available = activeTab === 'stories' ? storiesItems : activeTab === 'references' ? referenceItems : items
  return (
    <>
      <div role="status" className="gallery-empty">Some sources are unavailable.</div>
      {available?.length ? <GalleryItems {...props} /> : <SketchfabFilter {...props} />}
    </>
  )
}

/** Stays in reach without any models, or the visitor could not take the filter off again. */
function SketchfabFilter({
  activeTab,
  isOffline,
  sketchfabCategoryFilter,
  onSketchfabCategoryFilterChange,
}: GalleryContentProps) {
  if (activeTab !== '3dmodels' || isOffline || !onSketchfabCategoryFilterChange) return null
  return (
    <div className="gallery-3d-filter-bar">
      <button
        className={`gallery-3d-filter-btn${sketchfabCategoryFilter ? ' active' : ''}`}
        onClick={() => onSketchfabCategoryFilterChange(!sketchfabCategoryFilter)}
        title={sketchfabCategoryFilter ? 'Remove Cultural Heritage filter' : 'Apply Cultural Heritage filter for more relevant results'}
      >
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
          <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>
        </svg>
        Cultural Heritage only
      </button>
    </div>
  )
}

function GalleryItems(props: GalleryContentProps) {
  const {
    activeTab,
    items,
    isLoading,
    isOffline,
    onItemClick,
    isExpanded,
    storiesItems,
    isLoadingStories,
    referenceItems,
    isLoadingReferences,
  } = props

  // Webcams tab - custom rendering with WebcamGallery
  if (activeTab === 'webcams') {
    return <WebcamGallery items={items} isLoading={isLoading} isOffline={isOffline} />
  }

  // Stories tab — news cards linked to this site
  if (activeTab === 'stories') {
    if (isOffline) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty gallery-offline-notice">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"></path>
              <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
            </svg>
            <span>Stories require internet</span>
          </div>
        </div>
      )
    }

    if (isLoadingStories && (!storiesItems || storiesItems.length === 0)) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-loading">
            <div className="map-loading-spinner" />
          </div>
        </div>
      )
    }

    if (!isLoadingStories && (!storiesItems || storiesItems.length === 0)) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"></path>
            </svg>
            <span>No stories found for this site</span>
          </div>
        </div>
      )
    }

    return (
      <div className="gallery-grid-container">
        <div className="gallery-stories-list">
          {storiesItems!.map(item => {
            const screenshotUrl = item.screenshot_url || item.video.thumbnail_url
            const deepLink = item.youtube_deep_url || item.youtube_url || '#'
            return (
              <NewsCard
                key={item.id}
                size="sm"
                headlinesOnly
                headline={item.headline}
                postText={item.post_text}
                channelName={item.video.channel_name}
                publishedAt={item.video.published_at}
                significance={item.significance}
                newsCategory={item.news_category}
                speculativeTag={item.speculative_tag}
                screenshotUrl={screenshotUrl}
                deepLink={deepLink}
                videoId={item.video.id}
                videoTitle={item.video.title}
                durationMinutes={item.video.duration_minutes}
                timestampSeconds={item.timestamp_seconds}
                facts={item.facts}
                storyHref={storyHrefFor(item)}
              />
            )
          })}
        </div>
      </div>
    )
  }

  // References tab — web sources from stories + site reference links
  if (activeTab === 'references') {
    if (isLoadingReferences && (!referenceItems || referenceItems.length === 0)) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-loading">
            <div className="map-loading-spinner" />
          </div>
        </div>
      )
    }

    if (!isLoadingReferences && (!referenceItems || referenceItems.length === 0)) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"></path>
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path>
            </svg>
            <span>No references found for this site</span>
          </div>
        </div>
      )
    }

    return (
      <div className="gallery-grid-container">
        <div className="gallery-text-list">
          {referenceItems!.map((ref, i) => {
            const faviconUrl = ref.domain
              ? `https://www.google.com/s2/favicons?domain=${ref.domain}&sz=32`
              : undefined
            return (
              <a
                key={`${ref.url}-${i}`}
                href={ref.url}
                target="_blank"
                rel="noopener noreferrer"
                className="gallery-text-item"
              >
                <div className="gallery-text-icon">
                  {faviconUrl ? (
                    <img src={faviconUrl} alt="" style={{ width: 20, height: 20 }} />
                  ) : (
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"></path>
                      <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path>
                    </svg>
                  )}
                </div>
                <div className="gallery-text-content">
                  <div className="gallery-text-title">{ref.title}</div>
                  {ref.snippet && <div className="gallery-text-author">{ref.snippet}</div>}
                  <div className="gallery-text-source">
                    <span>{ref.domain}</span>
                    {ref.kind && <span style={{ opacity: 0.5, marginLeft: 6, fontSize: '0.85em' }}>{ref.kind}</span>}
                  </div>
                </div>
                <svg className="gallery-text-link" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
                  <polyline points="15 3 21 3 21 9"></polyline>
                  <line x1="10" y1="14" x2="21" y2="3"></line>
                </svg>
              </a>
            )
          })}
        </div>
      </div>
    )
  }

  // Videos tab - grid with play overlay on each thumbnail
  if (activeTab === 'videos') {
    if (isOffline) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty gallery-offline-notice">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <circle cx="12" cy="12" r="10"></circle>
              <polygon points="10 8 16 12 10 16 10 8"></polygon>
              <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
            </svg>
            <span>Videos require internet</span>
            <span className="gallery-subtext">Video sources are online-only</span>
          </div>
        </div>
      )
    }

    if (isLoading && items.length === 0) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-loading">
            <div className="map-loading-spinner" />
          </div>
        </div>
      )
    }

    if (!isLoading && items.length === 0) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <circle cx="12" cy="12" r="10"></circle>
              <polygon points="10 8 16 12 10 16 10 8"></polygon>
            </svg>
            <span>No videos found</span>
          </div>
        </div>
      )
    }

    return (
      <div className="gallery-grid-container">
        <div className="gallery-grid">
          {items.map((item, index) => (
            <div
              key={`${item.id}-${index}`}
              className="gallery-item"
              onClick={() => onItemClick(index)}
              title={item.title || 'Click to play'}
            >
              <LazyImage
                src={item.thumb}
                alt={item.title || ''}
                fallbackSrc='data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect fill="%23333" width="100" height="100"/></svg>'
              />
              <div className="gallery-video-overlay">
                <svg width="32" height="32" viewBox="0 0 24 24" fill="white" opacity="0.9">
                  <polygon points="8 5 19 12 8 19 8 5"></polygon>
                </svg>
              </div>
              <SourceFavicon
                source={item.source}
                original={item.original as Record<string, unknown>}
                className="gallery-item-favicon"
              />
            </div>
          ))}
        </div>
      </div>
    )
  }

  // Books and Papers tabs - display as a list (these items may not have images)
  if (activeTab === 'books' || activeTab === 'papers') {
    const tabLabel = activeTab === 'books' ? 'Books' : 'Papers'

    if (isOffline) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty gallery-offline-notice">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
              <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
            </svg>
            <span>{tabLabel} require internet</span>
            <span className="gallery-subtext">Library sources are online-only</span>
          </div>
        </div>
      )
    }

    if (isLoading && items.length === 0) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-loading">
            <div className="map-loading-spinner" />
          </div>
        </div>
      )
    }

    if (!isLoading && items.length === 0) {
      return (
        <div className="gallery-grid-container">
          <div className="gallery-empty">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
            </svg>
            <span>No {tabLabel.toLowerCase()} found</span>
          </div>
        </div>
      )
    }

    // Display as a list with optional covers
    return (
      <div className="gallery-grid-container">
        <div className="gallery-text-list">
          {items.map((item, index) => {
            const text = item.original as TextItem
            const sourceUrl = text.sourceUrl || text.url || ''
            const coverUrl = text.coverUrl || text.thumbnail_url
            const author = text.author || text.creator
            return (
              <a
                key={`${item.id}-${index}`}
                href={sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="gallery-text-item"
              >
                {coverUrl ? (
                  <div className="gallery-text-cover">
                    <LazyImage src={coverUrl} alt="" />
                  </div>
                ) : (
                  <div className="gallery-text-icon">
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
                      <polyline points="14 2 14 8 20 8"></polyline>
                      <line x1="16" y1="13" x2="8" y2="13"></line>
                      <line x1="16" y1="17" x2="8" y2="17"></line>
                    </svg>
                  </div>
                )}
                <div className="gallery-text-content">
                  <div className="gallery-text-title">{text.title}</div>
                  {author && <div className="gallery-text-author">{author}</div>}
                  {text.date && <div className="gallery-text-date">{text.date}</div>}
                  <div className="gallery-text-source">
                    <SourceFavicon
                      source={item.source}
                      original={item.original as Record<string, unknown>}
                      className="gallery-text-favicon"
                    />
                    {text.museum}
                  </div>
                </div>
                <svg className="gallery-text-link" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
                  <polyline points="15 3 21 3 21 9"></polyline>
                  <line x1="10" y1="14" x2="21" y2="3"></line>
                </svg>
              </a>
            )
          })}
        </div>
      </div>
    )
  }

  // Maps tab - show offline notice when offline
  if (activeTab === 'maps' && isOffline) {
    return (
      <div className="gallery-grid-container">
        <div className="gallery-empty gallery-offline-notice">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
            <path d="M12 22s-8-4.5-8-11.8A8 8 0 0 1 12 2a8 8 0 0 1 8 8.2c0 7.3-8 11.8-8 11.8z"/>
            <circle cx="12" cy="10" r="3"/>
            <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
          </svg>
          <span>Historical maps require internet</span>
          <span className="gallery-subtext">Map sources are online-only</span>
        </div>
      </div>
    )
  }

  // 3D Models tab - show offline notice when offline
  if (activeTab === '3dmodels' && isOffline) {
    return (
      <div className="gallery-grid-container">
        <div className="gallery-empty gallery-offline-notice">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
            <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>
            <polyline points="3.27 6.96 12 12.01 20.73 6.96"/>
            <line x1="12" y1="22.08" x2="12" y2="12"/>
            <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
          </svg>
          <span>3D models require internet</span>
          <span className="gallery-subtext">Sketchfab viewer is online-only</span>
        </div>
      </div>
    )
  }

  // Artifacts tab - show offline notice when offline
  if (activeTab === 'artifacts' && isOffline) {
    return (
      <div className="gallery-grid-container">
        <div className="gallery-empty gallery-offline-notice">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
            <path d="M12 2L2 7l10 5 10-5-10-5z"></path>
            <path d="M2 17l10 5 10-5"></path>
            <path d="M2 12l10 5 10-5"></path>
            <line x1="2" y1="2" x2="22" y2="22" strokeWidth="2"/>
          </svg>
          <span>Artifacts require internet</span>
          <span className="gallery-subtext">Smithsonian API is online-only</span>
        </div>
      </div>
    )
  }

  if (isLoading && items.length === 0) {
    return (
      <div className="gallery-grid-container">
        <SketchfabFilter {...props} />
        <div className="gallery-loading">
          <div className="map-loading-spinner" />
        </div>
      </div>
    )
  }

  if (!isLoading && items.length === 0) {
    return (
      <div className="gallery-grid-container">
        <SketchfabFilter {...props} />
        <div className="gallery-empty">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.5">
            <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
            <circle cx="8.5" cy="8.5" r="1.5" />
            <polyline points="21 15 16 10 5 21" />
          </svg>
          <span>No {activeTab} found</span>
        </div>
      </div>
    )
  }

  return (
    <>
      <SketchfabFilter {...props} />
      <GalleryGrid items={items} onItemClick={onItemClick} isExpanded={isExpanded} />
    </>
  )
}
