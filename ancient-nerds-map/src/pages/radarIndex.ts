import type { RadarMapItem } from '../components/RadarMap'
import { normalizeForSearch } from '../utils/searchUtils'

export interface RadarSummary extends RadarMapItem {
  original_name: string | null
  thumbnail_url?: string | null
  screenshot_url?: string | null
  wikipedia_url?: string | null
  wikidata_id?: string | null
  description?: string | null
  speculative_tag?: string | null
  avg_significance?: number | null
  confidence?: string | null
  data_sources?: string[]
  source?: string | null
  aliases: string[]
  event_kind: 'new_place' | 'new_evidence'
  first_seen: string | null
  updated_at: string | null
  last_mentioned: string | null
  site_id: string | null
  source_count: number
  period_start: number | null
  period_end: number | null
  location_conflict: boolean
  top_news_category: string | null
  is_speculative: boolean
  unique_channels: number
  unique_videos: number
}

export const defaultFilters = {
  query: '', event: '', status: '', category: '', period: '', sources: '',
  speculative: false, since: false,
}

export const FILTER_KEY = 'an.radar.filters.v1'
export const SEEN_KEY = 'an.radar.seen.v1'
export type RadarFilters = typeof defaultFilters

export function readFilters(): RadarFilters {
  try {
    const saved = JSON.parse(localStorage.getItem(FILTER_KEY) || 'null')
    const filters = { ...defaultFilters }
    if (saved && typeof saved === 'object') {
      for (const [k, value] of Object.entries(defaultFilters)) {
        if (typeof saved[k] === typeof value) Object.assign(filters, { [k]: saved[k] })
      }
    }
    return filters
  } catch {
    return defaultFilters
  }
}

export function readSeen(): Set<string> | null {
  try {
    const saved = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null')
    return Array.isArray(saved) ? new Set(saved) : null
  } catch {
    return null
  }
}

export function saveLocal(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
  } catch { /* Reading and filtering remain available in private browsing. */ }
}

export function eventTime(item: RadarSummary) {
  return item.event_kind === 'new_evidence'
    ? item.updated_at ?? item.last_mentioned ?? item.first_seen
    : item.first_seen
}

export function eventKey(item: RadarSummary) {
  return [item.id, item.event_kind, eventTime(item)].join('/')
}

export function publicRows(items: RadarSummary[]) {
  // A stale pre-index response must never turn review records into public links.
  return items.filter(row =>
    (row.enrichment_status === 'promoted' || row.enrichment_status === 'enriched') &&
    (row.event_kind === 'new_place' || row.event_kind === 'new_evidence') &&
    (!('source' in row) || row.source !== 'user')
  ).sort((a, b) => {
    const delta = (Date.parse(eventTime(b) || '') || 0) - (Date.parse(eventTime(a) || '') || 0)
    return delta || a.id.localeCompare(b.id)
  })
}

export function canPlot(item: RadarSummary) {
  return !item.location_conflict && item.lat != null && item.lon != null &&
    Number.isFinite(item.lat) && Number.isFinite(item.lon) &&
    Math.abs(item.lat) <= 90 && Math.abs(item.lon) <= 180
}

export function prepareSearch(items: RadarSummary[]) {
  return items.map(row => ({
    row,
    terms: normalizeForSearch([row.display_name, row.original_name, row.country, ...(row.aliases ?? [])].join(' ')),
  }))
}

export function filterIndex(index: ReturnType<typeof prepareSearch>, filters: RadarFilters, seen: Set<string> | null) {
  const words = normalizeForSearch(filters.query).trim().split(/\s+/)
  return index.filter(({ row, terms }) =>
    (filters.speculative || !row.is_speculative) &&
    (!filters.event || filters.event === row.event_kind) &&
    (!filters.status || filters.status === row.enrichment_status) &&
    (!filters.category || filters.category === row.top_news_category) &&
    (!filters.period || filters.period === row.period_name) &&
    (!filters.sources || (filters.sources === 'none' ? !row.source_count : row.source_count >= Number(filters.sources))) &&
    (!filters.since || !seen || !seen.has(eventKey(row))) &&
    words.every(word => terms.includes(word))
  ).map(({ row }) => row)
}
