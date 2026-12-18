import { normalizeForSearch } from '../utils/searchUtils'

export interface ReviewCase {
  id: string
  name: string
  status: string
  aliases: string[]
  country: string | null
  kind: 'proposal' | 'radar'
  review_version: string
  wikidata_id: string | null
  evidence_count: number
  ready: boolean
  conflict: boolean
  related: string[]
}
export function filterReviews(cases: ReviewCase[], view: string, search: string) {
  const q = normalizeForSearch(search.trim())
  return cases.filter(c => {
    const open = ['new', 'needs_decision', 'enriched'].includes(c.status)
    if (q && !normalizeForSearch([c.name, ...c.aliases, c.country, c.wikidata_id].join(' ')).includes(q)) return false
    switch (view) {
      case 'all': return true
      case 'review': return open
      case 'ready': return open && c.ready
      case 'duplicates': return open && (c.related.length > 0 || c.status === 'needs_decision')
      case 'conflicts': return open && c.conflict
      case 'approved': return ['approved', 'promoted'].includes(c.status)
      case 'rejected': return ['rejected', 'dismissed'].includes(c.status)
      default: return c.status === view
    }
  })
}
