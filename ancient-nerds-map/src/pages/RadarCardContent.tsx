import type { ReactNode } from 'react'
import { formatCoord } from '../utils/formatters'
import { SiteBadges, CountryFlag, CopyButton } from '../components/metadata'
import { SOURCE_CONFIG } from '../constants/colors'
import LazyImage from '../components/LazyImage'

// Only the public display fields shared by a Radar summary and a founder review.
export interface RadarCardData {
  display_name: string
  original_name: string | null
  enrichment_status: string
  enrichment_score: number | null
  country: string | null
  site_type: string | null
  period_name: string | null
  period_start: number | null
  lat: number | null
  lon: number | null
  mention_count: number
  top_news_category: string | null
  is_speculative: boolean
  location_conflict?: boolean
  thumbnail_url?: string | null
  screenshot_url?: string | null
  wikipedia_url?: string | null
  description?: string | null
  wikidata_id?: string | null
  confidence?: string | null
  data_sources?: string[] | null
  source?: string | null
  avg_significance?: number | null
  speculative_tag?: string | null
}

export interface ReviewNotes {
  submission_source?: string | null
  rejection_reason: string | null
  commons_url: string | null
  nearby_an_site: { site_id: string; name: string; distance_km: number } | null
  ai_reasoning: string | null
}

function StatusPill({ status }: { status: string }) {
  let label: string
  let cls: string
  let hint: string
  switch (status) {
    case 'promoted':
      label = 'Added'
      cls = 'lyra-status-added'
      hint = 'Promoted to the main sites database'
      break
    case 'enriched':
      label = 'Enriched'
      cls = 'lyra-status-enriched'
      hint = 'Enriched with Wikipedia/Wikidata metadata'
      break
    case 'rejected':
      label = 'Rejected'
      cls = 'lyra-status-rejected'
      hint = 'Rejected — does not meet quality criteria'
      break
    case 'dismissed':
      label = 'Dismissed'
      cls = 'lyra-status-rejected'
      hint = 'Dismissed by founder review'
      break
    case 'matched':
      label = 'Matched'
      cls = 'lyra-status-added'
      hint = 'Merged into an existing database site'
      break
    default:
      label = 'Processing'
      cls = 'lyra-status-pending'
      hint = 'Waiting for enrichment'
  }
  return <span className={`lyra-status-pill ${cls}`} title={hint}>{label}</span>
}

export const DATA_SOURCE_LABELS: Record<string, { abbr: string; title: string }> = {
  wikidata: { abbr: 'W', title: 'Wikidata' },
  wikipedia: { abbr: 'WP', title: 'Wikipedia' },
  ai_research: { abbr: 'AI', title: 'AI Research' },
  db_match: { abbr: 'DB', title: 'Database Match' },
  ancient_nerds: { abbr: 'AN', title: 'ANCIENT NERDS Originals' },
  lyra: { abbr: 'RAD', title: 'ANCIENT NERDS Radar' },
}

const SCORE_WEIGHTS = [
  { key: 'name', label: 'Name', points: 25, check: () => true },
  { key: 'coords', label: 'Coords', points: 20, check: (d: RadarCardData) => d.lat != null && d.lon != null },
  { key: 'country', label: 'Country', points: 10, check: (d: RadarCardData) => !!d.country },
  { key: 'category', label: 'Category', points: 10, check: (d: RadarCardData) => !!d.site_type },
  { key: 'period', label: 'Period', points: 10, check: (d: RadarCardData) => !!d.period_name },
  { key: 'desc', label: 'Desc', points: 10, check: (d: RadarCardData) => !!d.description && d.description.length >= 50 },
  { key: 'wiki', label: 'Wiki URL', points: 5, check: (d: RadarCardData) => !!d.wikipedia_url },
  { key: 'thumb', label: 'Thumb', points: 5, check: (d: RadarCardData) => !!d.thumbnail_url },
  { key: 'wikidata', label: 'Wikidata', points: 5, check: (d: RadarCardData) => !!d.wikidata_id },
] as const

function scoreColor(pct: number): string {
  // Power curve so 75% = yellow, 85% = yellow-green, 95%+ = green
  const hue = Math.round(Math.pow(pct / 100, 2.5) * 120)
  return `hsl(${hue}, 72%, 55%)`
}

export const CATEGORY_GROUPS: Record<string, string> = {
  excavation: 'fieldwork', survey: 'fieldwork', underwater: 'fieldwork',
  artifact: 'analysis', dating: 'analysis', bioarchaeology: 'analysis', epigraphy: 'analysis',
  remote_sensing: 'tech', technology: 'tech', archaeoastronomy: 'tech',
  conservation: 'heritage', heritage: 'heritage', art: 'heritage', architecture: 'heritage',
  theory: 'other', general: 'other', speculative: 'other',
}

function getCategoryGroup(category: string): string {
  return CATEGORY_GROUPS[category] || 'other'
}

function ScoreBreakdown({ item, reasoning }: { item: RadarCardData; reasoning?: string | null }) {
  // The percentage comes from the API (_score_sql in api/routes/radar.py), the
  // same number the list was sorted by. SCORE_WEIGHTS only labels the chips —
  // recomputing the total here is how the two drifted apart on 167 cards.
  const pct = item.enrichment_score

  return (
    <div className="lyra-score-section">
      <div className="lyra-score-header" title={pct == null ? undefined : `Data completeness: ${pct}/100 points. Higher scores mean more metadata (coordinates, period, category, description, images) was found for this site.`}>
        {pct != null && <span className="lyra-discovery-percentage" style={{ color: scoreColor(pct) }}>{pct}%</span>}
        <div className="lyra-score-badges">
          {item.source === 'user' && item.enrichment_status === 'enriched'
            ? <span className="lyra-status-pill lyra-status-pending">Awaiting review</span>
            : <StatusPill status={item.enrichment_status} />}
          {item.confidence && (
            <div className="radar-confidence-wrapper">
              <span className={`lyra-status-pill lyra-confidence-${item.confidence}`} title={`AI confidence: ${item.confidence}`}>
                {item.confidence}
              </span>
              {reasoning && (
                <div className="radar-ai-tooltip">{reasoning}</div>
              )}
            </div>
          )}
          {item.mention_count > 1 && (
            <span className="lyra-discovery-mentions" title={`Mentioned in ${item.mention_count} news items`}>
              {item.mention_count}x
            </span>
          )}
        </div>
      </div>
      {pct != null && (
        <div className="lyra-score-breakdown">
          {SCORE_WEIGHTS.map(w => {
            const filled = w.check(item)
            return (
              <div key={w.key} className={`lyra-score-bar ${filled ? 'lyra-score-bar-filled' : ''}`}>
                <span className="lyra-score-label">{w.label}</span>
                <span className="lyra-score-points">{w.points}</span>
              </div>
            )
          })}
        </div>
      )}
      <div className="lyra-score-sources">
        <span className="lyra-score-sources-label">Sources:</span>
        {item.data_sources?.length ? (
          item.data_sources.map(src => {
            const info = DATA_SOURCE_LABELS[src]
            if (!info) return null
            return <span key={src} className="lyra-source-tag" title={info.title}>{info.abbr}</span>
          })
        ) : (
          <span className="lyra-source-empty">&mdash;</span>
        )}
      </div>
      {item.avg_significance != null && (
        <div className="radar-significance">
          <span>Story importance</span>
          <div className="radar-significance-bar">
            <div className="radar-significance-fill"
                 style={{ width: `${(item.avg_significance / 10) * 100}%` }} />
          </div>
          <span>{item.avg_significance}/10</span>
        </div>
      )}
    </div>
  )
}

/** The site database files visitors' submissions under the community source. */
export function siteSource(source: string) {
  return source === 'user' ? 'ancient_nerds_community' : source
}

function DbSourceBadge({ source }: { source: string | null }) {
  if (!source) return null
  const cfg = SOURCE_CONFIG[siteSource(source)]
  if (!cfg) return null
  return (
    <span
      className="lyra-db-badge" title={cfg.name}
      style={{ background: cfg.color + '25', color: cfg.color, borderColor: cfg.color + '55' }}
    >
      {cfg.abbr}
    </span>
  )
}

function webUrl(url?: string | null) {
  return url && /^https?:\/\//i.test(url) ? url : undefined
}

function imageUrl(url?: string | null) {
  return url && /^\/(?![\/\\])/.test(url) ? url : webUrl(url)
}

export function RadarCardContent({ item, onOpen, priority, review, children }: {
  item: RadarCardData
  onOpen: () => void
  priority: boolean
  review?: ReviewNotes
  children?: ReactNode
}) {
  const thumb = imageUrl(item.thumbnail_url)
  const capture = imageUrl(item.screenshot_url)
  const image = thumb || capture
  const wikipedia = webUrl(item.wikipedia_url)
  const commons = webUrl(review?.commons_url)
  const wikidata = item.wikidata_id && /^Q[1-9]\d*$/.test(item.wikidata_id) ? item.wikidata_id : null
  return (
    <>
      <div className="lyra-discovery-name-block">
        <h3 className="lyra-discovery-name">
          {item.display_name}
          <CopyButton text={item.display_name} title="Copy site name" size={14} />
          <DbSourceBadge source={item.source ?? null} />
        </h3>
        {item.original_name && (
          <span className="lyra-discovery-original-name">
            Corrected from "{item.original_name}"
          </span>
        )}
        {review?.submission_source && /^https?:\/\//i.test(review.submission_source) && (
          <a href={review.submission_source} target="_blank" rel="noopener noreferrer">Submitted source</a>
        )}
      </div>

      {children}
      {item.location_conflict && <div className="radar-speculative-badge">Location disputed</div>}
      {item.is_speculative && (
        <span className="radar-speculative-badge">
          &#9888; Speculative{item.speculative_tag && ' · ' + item.speculative_tag.replace(/_/g, ' ')}
        </span>
      )}

      {/* Rejection reason */}
      {review?.rejection_reason && (
        <div className="lyra-discovery-rejection">
          {review.rejection_reason}
        </div>
      )}

      {/* Nearby AN site proximity warning */}
      {review?.nearby_an_site && (
        <div className="lyra-discovery-nearby-an">
          Near AN site: {review.nearby_an_site.name} ({review.nearby_an_site.distance_km} km)
        </div>
      )}

      {(item.country || (item.lat != null && item.lon != null)) && (
        <div className="lyra-discovery-country-row">
          {item.country && <CountryFlag country={item.country} size="md" showName />}
          {item.lat != null && item.lon != null && (
            <span className="lyra-discovery-coords">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10"></circle>
                <line x1="2" y1="12" x2="22" y2="12"></line>
                <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path>
              </svg>
              {formatCoord(item.lat!, true)}, {formatCoord(item.lon!, false)}
              <CopyButton text={`${formatCoord(item.lat!, true)}, ${formatCoord(item.lon!, false)}`} title="Copy coordinates" />
            </span>
          )}
        </div>
      )}

      <SiteBadges category={item.site_type} period={item.period_name} periodStart={item.period_start} size="md" />
      {item.top_news_category && item.top_news_category !== 'general' && (
        <span className={`radar-category-chip radar-category-chip--${getCategoryGroup(item.top_news_category)}`}>
          {item.top_news_category.replace(/_/g, ' ')}
        </span>
      )}

      {image && (
        <button type="button" className="lyra-discovery-image-wrap lyra-image-clickable"
          key={image} aria-label={'Site details for ' + item.display_name}
          style={{ display: 'block', width: '100%', border: 0, padding: 0, background: 'transparent' }}
          onClick={onOpen}
        >
          <LazyImage
            src={image}
            fallbackSrc={thumb && capture && thumb !== capture ? capture : undefined}
            alt={item.display_name || ''}
            className="lyra-discovery-image"
            loading={priority ? 'eager' : 'lazy'}
            fetchPriority={priority ? 'high' : 'auto'}
            onError={(e) => {
              // Hide entire image wrapper if all sources fail
              const wrap = (e.target as HTMLElement).closest('.lyra-discovery-image-wrap')
              if (wrap) (wrap as HTMLElement).style.display = 'none'
            }}
          />
          <span className="lyra-image-hover-overlay">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="16" x2="12" y2="12" />
              <line x1="12" y1="8" x2="12.01" y2="8" />
            </svg>
            <span>Site Details</span>
          </span>
        </button>
      )}

      {item.description && (
        <div className="lyra-discovery-description-section">
          <p className="lyra-discovery-description lyra-description-clamped">
            {item.description}
          </p>
        </div>
      )}

      {(wikipedia || wikidata || commons) && (
        <div className="lyra-wiki-links-row">
          {wikipedia && (
            <a
              href={wikipedia}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link"
            >
              <img loading="lazy" src="https://www.google.com/s2/favicons?domain=wikipedia.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Wikipedia
            </a>
          )}
          {wikidata && (
            <a
              href={`https://www.wikidata.org/wiki/${wikidata}`}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link lyra-wikidata-link"
            >
              <img loading="lazy" src="https://www.google.com/s2/favicons?domain=wikidata.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Wikidata
            </a>
          )}
          {commons && (
            <a
              href={commons}
              target="_blank"
              rel="noopener noreferrer"
              className="lyra-wiki-link lyra-wikidata-link"
            >
              <img loading="lazy" src="https://www.google.com/s2/favicons?domain=commons.wikimedia.org&sz=32" alt="" className="lyra-link-favicon" onError={e => { (e.target as HTMLImageElement).style.display = 'none' }} />
              Commons
            </a>
          )}
        </div>
      )}

      <ScoreBreakdown item={item} reasoning={review?.ai_reasoning} />
    </>
  )
}
