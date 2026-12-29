/**
 * Export and import utilities for the Database Audit page.
 *
 * Exports: Converts the compact AuditSite[] format into downloadable CSV, JSON, and GeoJSON files.
 * Imports: Parses CSV, JSON, and GeoJSON files into ParsedSite[] for upload preview.
 */

import { validCoordinatePair } from './coordinateParser'

export interface ParsedSite {
  name: string
  lat?: number
  lon?: number
  site_type?: string
  period_name?: string
  period_start?: number
  country?: string
  description?: string
  source_url?: string
  thumbnail_url?: string
  card_description?: string
  confidence_score?: number
  description_citations?: { n: number; url: string; title: string; domain: string }[]
  reference_links?: { url: string; title?: string; domain?: string; link_type?: string; quality?: string }[]
  hero_url?: string
  hero_attribution_url?: string
  existing_id?: string  // explicit site id from a re-uploaded export (updates the matching row)
  _status?: 'insert' | 'update' | 'error'
  _error?: string
  _matchedId?: string  // ID of existing site if this is an update
  _currentData?: Record<string, string | number | null | undefined>  // Current DB values for diff display
  _changedFields?: string[]  // Fields that differ from current DB values
}

interface AuditSite {
  id: string
  n: string        // name
  la: number       // lat
  lo: number       // lon
  s: string        // source_id
  t?: string       // site_type
  p?: number       // period_start
  pn?: string      // period_name
  d?: string       // description
  c?: string       // country
  u?: string       // source_url
  i?: string       // thumbnail_url
  cd?: string      // card_description
  cf?: number      // confidence_score
  dc?: ParsedSite['description_citations']
  eb?: string      // edited_by
  ea?: string      // edited_at
  hu?: string      // hero_url
  ha?: string      // hero_attribution_url
  rf?: { u: string; t?: string | null; d?: string; k?: string }[]  // reference_links (shortkey — matches /api/sites/all)
}

// Expand shortkey refs to the full-name shape used in downloads.
function expandRefs(rf: AuditSite['rf']): { url: string; title?: string; domain?: string; link_type?: string }[] {
  if (!rf || !rf.length) return []
  return rf.map(r => ({
    url: r.u,
    title: r.t ?? undefined,
    domain: r.d,
    link_type: r.k,
  }))
}

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

function dateSuffix(): string {
  return new Date().toISOString().slice(0, 10) // YYYY-MM-DD
}

function csvEscape(value: string | number | undefined | null): string {
  if (value == null) return ''
  const str = String(value)
  if (str.includes(',') || str.includes('"') || str.includes('\n') || str.includes('\r')) {
    return '"' + str.replace(/"/g, '""') + '"'
  }
  return str
}

export function exportCSV(sites: AuditSite[]) {
  const headers = [
    'id', 'name', 'latitude', 'longitude', 'source_id', 'site_type',
    'period_start', 'period_name', 'country', 'description',
    'source_url', 'thumbnail_url', 'card_description', 'edited_by', 'edited_at',
    'hero_url', 'hero_attribution_url', 'reference_links',
  ]

  const rows = sites.map(s => [
    csvEscape(s.id),
    csvEscape(s.n),
    csvEscape(s.la),
    csvEscape(s.lo),
    csvEscape(s.s),
    csvEscape(s.t),
    csvEscape(s.p),
    csvEscape(s.pn),
    csvEscape(s.c),
    csvEscape(s.d),
    csvEscape(s.u),
    csvEscape(s.i),
    csvEscape(s.cd),
    csvEscape(s.eb),
    csvEscape(s.ea),
    csvEscape(s.hu),
    csvEscape(s.ha),
    csvEscape(s.rf && s.rf.length ? JSON.stringify(expandRefs(s.rf)) : ''),
  ].join(','))

  const csv = '\uFEFF' + headers.join(',') + '\n' + rows.join('\n')
  downloadBlob(csv, `ancient-nerds-csv-${dateSuffix()}.csv`, 'text/csv;charset=utf-8')
}

export function exportJSON(sites: AuditSite[]) {
  const expanded = sites.map(s => ({
    id: s.id,
    name: s.n,
    latitude: s.la,
    longitude: s.lo,
    source_id: s.s,
    site_type: s.t ?? null,
    period_start: s.p ?? null,
    period_name: s.pn ?? null,
    country: s.c ?? null,
    description: s.d ?? null,
    source_url: s.u ?? null,
    thumbnail_url: s.i ?? null,
    card_description: s.cd ?? null,
    edited_by: s.eb ?? null,
    edited_at: s.ea ?? null,
    hero_url: s.hu ?? null,
    hero_attribution_url: s.ha ?? null,
    reference_links: expandRefs(s.rf),
  }))

  const output = {
    exported_at: new Date().toISOString(),
    count: expanded.length,
    sites: expanded,
  }

  const json = JSON.stringify(output, null, 2)
  downloadBlob(json, `ancient-nerds-json-${dateSuffix()}.json`, 'application/json')
}

export function exportGeoJSON(sites: AuditSite[]) {
  const features = sites
    .filter(s => !(s.la === 0 && s.lo === 0))
    .map(s => ({
      type: 'Feature' as const,
      geometry: {
        type: 'Point' as const,
        coordinates: [s.lo, s.la],
      },
      properties: {
        id: s.id,
        name: s.n,
        source_id: s.s,
        site_type: s.t ?? null,
        period_start: s.p ?? null,
        period_name: s.pn ?? null,
        country: s.c ?? null,
        description: s.d ?? null,
        source_url: s.u ?? null,
        thumbnail_url: s.i ?? null,
        card_description: s.cd ?? null,
        edited_by: s.eb ?? null,
        edited_at: s.ea ?? null,
        hero_url: s.hu ?? null,
        hero_attribution_url: s.ha ?? null,
        reference_links: expandRefs(s.rf),
      },
    }))

  const geojson = {
    type: 'FeatureCollection' as const,
    metadata: {
      exported_at: new Date().toISOString(),
      count: features.length,
    },
    features,
  }

  const json = JSON.stringify(geojson, null, 2)
  downloadBlob(json, `ancient-nerds-geojson-${dateSuffix()}.geojson`, 'application/geo+json')
}


// =============================================================================
// Parse functions — import CSV, JSON, GeoJSON into ParsedSite[]
// =============================================================================

// Column name mapping: various header names → ParsedSite field
type UploadField = Exclude<keyof ParsedSite, `_${string}`>
const HEADER_MAP: Record<string, UploadField> = {
  id: 'existing_id', existing_id: 'existing_id',
  name: 'name', title: 'name', site_name: 'name', n: 'name',
  latitude: 'lat', lat: 'lat', la: 'lat',
  longitude: 'lon', lng: 'lon', lon: 'lon', lo: 'lon',
  type: 'site_type', site_type: 'site_type', category: 'site_type', t: 'site_type',
  period_name: 'period_name', period: 'period_name', pn: 'period_name',
  period_start: 'period_start', p: 'period_start',
  country: 'country', c: 'country', location: 'country',
  description: 'description', desc: 'description', d: 'description',
  source_url: 'source_url', url: 'source_url', u: 'source_url',
  thumbnail_url: 'thumbnail_url', image: 'thumbnail_url', i: 'thumbnail_url',
  card_description: 'card_description', cd: 'card_description',
  confidence_score: 'confidence_score', cf: 'confidence_score',
  hero_url: 'hero_url', hero_image_url: 'hero_url', hu: 'hero_url',
  hero_attribution_url: 'hero_attribution_url', attribution_url: 'hero_attribution_url', ha: 'hero_attribution_url',
  reference_links: 'reference_links', rl: 'reference_links', rf: 'reference_links',
  description_citations: 'description_citations', dc: 'description_citations',
}

function invalidRow(site: ParsedSite, reason: string): ParsedSite {
  return { ...site, _status: 'error', _error: reason }
}

// Mirrors the per-site upload limit in api/routes/sites.py.
const MAX_REFERENCE_LINKS = 5

function mapRow(raw: Record<string, unknown>): ParsedSite {
  const site: ParsedSite = { name: '' }
  for (const [key, value] of Object.entries(raw)) {
    if (value == null || (typeof value === 'string' && !value.trim())) continue
    const header = key.toLowerCase().trim()
    if (!Object.prototype.hasOwnProperty.call(HEADER_MAP, header)) continue
    const field = HEADER_MAP[header]
    if (field === 'lat' || field === 'lon' || field === 'period_start' || field === 'confidence_score') {
      const n = typeof value === 'string' ? Number(value) : value
      if (typeof n !== 'number' || !Number.isFinite(n) ||
          (field === 'period_start' && !Number.isInteger(n))) {
        return invalidRow(site, 'Invalid ' + field)
      }
      site[field] = n
    } else if (field === 'reference_links' || field === 'description_citations') {
      // Accept arrays (from JSON/GeoJSON) or JSON-encoded strings (from CSV).
      let parsed: unknown
      try {
        parsed = typeof value === 'string' ? JSON.parse(value) : value
      } catch {
        return invalidRow(site, 'Invalid JSON in ' + field)
      }
      if (header === 'rf' && Array.isArray(parsed) && parsed.every(item => typeof item?.u === 'string')) {
        parsed = expandRefs(parsed)
      }
      if (!Array.isArray(parsed) || parsed.some(item => typeof item?.url !== 'string' || !item.url.trim())) {
        return invalidRow(site, 'Invalid ' + field)
      }
      if (field === 'reference_links' && parsed.length > MAX_REFERENCE_LINKS) {
        return invalidRow(site, `At most ${MAX_REFERENCE_LINKS} reference links per site`)
      }
      site[field] = parsed
    } else {
      if (typeof value !== 'string' && typeof value !== 'number') return invalidRow(site, 'Invalid ' + field)
      site[field] = String(value).trim()
    }
  }
  if (!site.name) return invalidRow(site, 'Missing site name')
  // Both may be omitted on an update. One axis alone would leave the geometry inconsistent.
  if (site.lat != null || site.lon != null) {
    if (site.lat == null || site.lon == null || !validCoordinatePair(site.lat, site.lon)) {
      return invalidRow(site, 'Invalid or incomplete coordinates')
    }
  }
  return site
}

// Inverse of csvEscape: doubled quotes are literal, and only unquoted newlines end a row.
// A quote opens a quoted field only at its start. Later in an unquoted field it is text (5" blade).
function* csvRecords(text: string): Generator<string[]> {
  let row: string[] = []
  let field = ''
  let quoted = false
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (ch === '"' && (quoted || !field.trim())) {
      if (quoted && text[i + 1] === '"') {
        field += '"'
        i++
      } else {
        quoted = !quoted
      }
    } else if (!quoted && (ch === ',' || ch === '\r' || ch === '\n')) {
      row.push(field.trim())
      field = ''
      if (ch !== ',') {
        if (row.length > 1 || row[0]) yield row
        row = []
        if (ch === '\r' && text[i + 1] === '\n') i++
      }
    } else {
      field += ch
    }
  }
  if (quoted) throw new Error('Unclosed quote in CSV')
  if (row.length || field.trim()) yield [...row, field.trim()]
}

export function parseCSV(text: string): ParsedSite[] {
  let headers: string[] | undefined
  const results: ParsedSite[] = []
  for (const values of csvRecords(text)) {
    if (!headers) {
      headers = values.map(h => h.replace(/^'|'$/g, '').trim())
      continue
    }
    if (values.length > headers.length) throw new Error('Too many columns in CSV row ' + (results.length + 2))
    results.push(mapRow(Object.fromEntries(headers.map((h, i) => [h, values[i]]))))
  }
  return results
}

export function parseJSON(text: string): ParsedSite[] {
  const data = JSON.parse(text)
  if (data?.type === 'FeatureCollection') return parseFeatures(data)
  const rows = Array.isArray(data) ? data : data?.sites ?? data?.features
  if (!Array.isArray(rows)) throw new Error('Expected an array of sites')
  return rows.map(mapRow)
}

export function parseGeoJSON(text: string): ParsedSite[] {
  return parseFeatures(JSON.parse(text))
}

interface SiteFeature {
  geometry?: { coordinates?: unknown[] }
  properties?: Record<string, unknown>
}

function parseFeatures(data: { type: string; features: SiteFeature[] }): ParsedSite[] {
  if (data?.type !== 'FeatureCollection' || !Array.isArray(data.features)) throw new Error('Expected a GeoJSON FeatureCollection')
  return data.features.map(f => {
    const coords = f.geometry?.coordinates
    if (!f.geometry) return mapRow(f.properties ?? {})
    if (!Array.isArray(coords) || coords.length < 2) return invalidRow(mapRow(f.properties ?? {}), 'Invalid GeoJSON coordinates')
    return mapRow({ ...f.properties, lon: coords[0], lat: coords[1] })
  })
}

const PREVIEW_FIELDS = {
  name: 'n', lat: 'la', lon: 'lo', site_type: 't', period_name: 'pn', period_start: 'p',
  country: 'c', description: 'd', source_url: 'u', thumbnail_url: 'i', card_description: 'cd',
  confidence_score: 'cf', hero_url: 'hu', hero_attribution_url: 'ha',
} as const satisfies Partial<Record<UploadField, keyof AuditSite>>

// Order matters for reference scores. JSON object key order does not.
function metadataChanged(incoming?: Record<string, unknown>[], current?: Record<string, unknown>[]): boolean {
  if (!incoming?.length) return false
  if (!current || incoming.length !== current.length) return true
  return incoming.some((item, index) => {
    const before = current[index]
    return Object.keys({ ...before, ...item }).some(key => before[key] !== item[key])
  })
}

/** Match the preview to the same ID the API will update. A row without an ID belongs to the target
 *  source: its name must be unique there, and the same name elsewhere is another record. */
export function previewUpload(rows: ParsedSite[], sites: AuditSite[], target: string): ParsedSite[] {
  const byId = new Map(sites.map(site => [site.id, site]))
  const byName = new Map<string, AuditSite | null>()
  for (const site of sites) {
    if (site.s !== target) continue
    const name = site.n.toLowerCase()
    byName.set(name, byName.has(name) ? null : site)
  }
  const fields = Object.keys(PREVIEW_FIELDS) as (keyof typeof PREVIEW_FIELDS)[]
  return rows.map(row => {
    if (row._status === 'error') return row
    const current = row.existing_id ? byId.get(row.existing_id) : byName.get(row.name.toLowerCase())
    if (current === null) return invalidRow(row, 'Multiple sites match this name. Supply a site ID.')
    if (!current) {
      if (row.existing_id) return invalidRow(row, 'Unknown site ID: ' + row.existing_id)
      if (row.lat == null || row.lon == null) return invalidRow(row, 'Missing coordinates for a new site')
      return { ...row, _status: 'insert' }
    }

    const old: NonNullable<ParsedSite['_currentData']> = {}
    const changed: string[] = []
    for (const field of fields) {
      if (!(field in row)) continue
      old[field] = current[PREVIEW_FIELDS[field]] ?? null
      if (row[field] !== old[field]) changed.push(field)
    }
    if (metadataChanged(row.description_citations, current.dc)) changed.push('description_citations')
    if (metadataChanged(row.reference_links, expandRefs(current.rf))) changed.push('reference_links')
    return { ...row, _status: 'update', _matchedId: current.id, _currentData: old, _changedFields: changed }
  })
}

export function hasUploadChanges(row: ParsedSite): boolean {
  return row._status === 'insert' || (row._status === 'update' && !!row._changedFields?.length)
}

// Re-sending unchanged links would replace their scores with the upload defaults.
export function uploadMetadata(row: ParsedSite, key: 'description_citations' | 'reference_links') {
  return row._status === 'insert' || row._changedFields?.includes(key) ? row[key] : null
}
