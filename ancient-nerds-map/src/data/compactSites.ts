import type { Site } from '../types/data'

/** The maximum page size of /sites/all (api/routes/sites.py). */
export const SITE_PAGE_LIMIT = 100000

/**
 * One site of `/api/sites/all`. `fields=globe` sends only id, n, la, lo, s, t, p, pn, c;
 * a pinned snapshot may lack t, p, pn and c as well, so they count as null when absent.
 */
export interface ApiSite {
  id: string
  n: string
  la: number
  lo: number
  s: string
  t?: string | null
  p?: number | null
  pn?: string
  c?: string
  d?: string
  cd?: string
  i?: string
  u?: string
  an?: string[]
  wu?: string
  sl?: string
  rf?: Array<{ u: string; t: string; d: string; k: string }>
  dc?: Array<{ n: number; url: string; title: string; domain: string }>
}

/** The fields `fields=globe` leaves out (the ones search and popups read). */
type SiteDetailFields = Pick<Site,
  'description' | 'cardDescription' | 'image' | 'sourceUrl' | 'altNames' |
  'bestWikiUrl' | 'sourceLanguage' | 'referenceLinks' | 'descriptionCitations'>

export function detailFieldsOf(s: ApiSite): SiteDetailFields {
  return {
    description: s.d || undefined,
    cardDescription: s.cd || undefined,
    image: s.i || null,
    sourceUrl: s.u || undefined,
    altNames: s.an || undefined,
    bestWikiUrl: s.wu || undefined,
    sourceLanguage: s.sl || undefined,
    referenceLinks: s.rf || undefined,
    descriptionCitations: s.dc || undefined,
  }
}

export function toSite(s: ApiSite): Site {
  return {
    id: s.id,
    name: s.n,
    lat: s.la,
    lon: s.lo,
    sourceId: s.s,
    type: s.t || undefined,
    periodStart: s.p ?? null,
    periodEnd: null,
    period: s.pn || undefined,  // User-edited period name from database
    location: s.c || undefined,
    ...detailFieldsOf(s),
  }
}

export function siteRows(data: { sites?: ApiSite[] }, missing = 'Response has no sites list'): ApiSite[] {
  if (!Array.isArray(data?.sites)) throw new Error(missing)
  return data.sites
}
