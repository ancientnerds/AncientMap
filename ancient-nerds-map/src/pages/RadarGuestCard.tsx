import { memo, useState } from 'react'
import { canPlot, eventTime, type RadarSummary } from './radarIndex'
import { RadarCardContent, DATA_SOURCE_LABELS } from './RadarCardContent'

interface RadarGuestCardProps {
  row: RadarSummary
  selected: boolean
  onSelect: (id: string) => void
  priority: boolean
}

const dateFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
})

// Public cards use the index only. The selected record's details and verified
// citations are loaded by RadarDiscover when the visitor opens the card.
export default memo(function RadarGuestCard({ row, selected, onSelect, priority }: RadarGuestCardProps) {
  const [expanded, setExpanded] = useState(false)
  if (row.source === 'user' || !['enriched', 'promoted'].includes(row.enrichment_status)) return null

  const hasLocation = canPlot(row)
  const item = hasLocation ? row : { ...row, lat: null, lon: null }
  const time = eventTime(row)
  const date = time && Number.isFinite(Date.parse(time)) ? dateFormat.format(new Date(time)) : null
  const sources = [...new Set(row.data_sources ?? [])].flatMap(key => DATA_SOURCE_LABELS[key]?.title || [])
  const videos = row.source_count ?? row.unique_videos ?? 0
  const channels = row.unique_channels
  const open = () => onSelect(row.id)

  return (
    <article className="lyra-discovery-card radar-guest-card">
      <RadarCardContent item={item} priority={priority} onOpen={open}>
        <div className="lyra-discovery-country-row">
          <span className="lyra-source-tag">{row.event_kind === 'new_place' ? 'New place' : 'New evidence'}</span>
          {date && time && <time dateTime={time}>{date}</time>}
        </div>
        {!hasLocation && !row.location_conflict && <span className="radar-speculative-badge">No coordinates</span>}
      </RadarCardContent>
      {sources.length > 0 && (
        <div className="lyra-collapsible">
          <button type="button" className="lyra-collapsible-header" aria-expanded={expanded}
            onClick={() => setExpanded(value => !value)}>
            <span className="lyra-collapsible-arrow" aria-hidden="true">{expanded ? '▾' : '▸'}</span>
            Sources ({sources.length})
          </button>
          {expanded && (
            <div className="lyra-discovery-sources">
              {sources.map(source => <span key={source} className="lyra-source-chip">{source}</span>)}
            </div>
          )}
        </div>
      )}
      <div className="lyra-collapsible">
        <button type="button" data-radar-open className="lyra-collapsible-header"
          aria-pressed={selected} aria-haspopup="dialog" aria-label={'Open details and sources for ' + row.display_name}
          onClick={open}>
          <span className="lyra-collapsible-arrow" aria-hidden="true">▸</span>
          Details · {videos} {videos === 1 ? 'video' : 'videos'}
          {channels > 0 && ' from ' + channels + (channels === 1 ? ' channel' : ' channels')}
        </button>
      </div>
    </article>
  )
})
