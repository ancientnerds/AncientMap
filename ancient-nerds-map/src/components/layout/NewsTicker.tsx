/**
 * NewsTicker — NERV-style scrolling ticker tape.
 * Replaces static stats bar with a crawling readout of key stats.
 * Content is doubled for seamless infinite loop.
 */

import { useMemo } from 'react'
import type { NewsStats } from '../../types/news'
import { timeAgo } from '../../utils/formatters'
import './news-ticker.css'

interface NewsTickerProps {
  stats: NewsStats | null
  totalDisplayed: number
}

function formatHours(h: number): string {
  const hours = Math.round(h)
  return hours >= 24 ? `${Math.floor(hours / 24)}d ${hours % 24}h` : `${hours}h`
}

export default function NewsTicker({ stats, totalDisplayed }: NewsTickerProps) {
  const items = useMemo(() => {
    if (!stats) return []
    const parts: string[] = []
    parts.push(`${stats.total_items.toLocaleString()} stories extracted`)
    parts.push(`${stats.total_videos.toLocaleString()} videos processed`)
    parts.push(`${stats.total_channels} channels monitored`)
    parts.push(`${formatHours(stats.total_duration_hours)} of footage analyzed`)
    if (stats.latest_item_date) {
      parts.push(`latest: ${timeAgo(stats.latest_item_date)}`)
    }
    if (stats.rejected) {
      const total = stats.rejected.low_significance + stats.rejected.duplicate + stats.rejected.verified_rejected
      if (total > 0) parts.push(`${total} filtered out`)
    }
    if (stats.total_articles > 0) {
      parts.push(`${stats.total_articles} weekly journals`)
    }
    parts.push(`${totalDisplayed} displayed`)
    return parts
  }, [stats, totalDisplayed])

  if (items.length === 0) return null

  return (
    <div className="news-ticker">
      <div className="news-ticker-track">
        {items.map((text, i) => (
          <span key={i}>&#9679; {text}</span>
        ))}
        {items.map((text, i) => (
          <span key={`dup-${i}`}>&#9679; {text}</span>
        ))}
      </div>
    </div>
  )
}
