import { afterEach, expect, it, vi } from 'vitest'
import { validCoordinatePair } from '../coordinateParser'
import { exportCSV, hasUploadChanges, parseCSV, parseGeoJSON, parseJSON, previewUpload } from '../exportFormats'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('round-trips an audit export with quoted text, line breaks and reference links', async () => {
  const download = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  vi.stubGlobal('document', { createElement: () => ({ click: vi.fn() }) })
  const name = 'Hill "A", West'
  const description = 'Line 1\r\n\r\nLine 2, "stone"\nLine 3'
  const ref = { u: 'https://example.org/a', t: 'Quote "B", 24', d: 'example.org', k: 'museum' }
  exportCSV([
    { id: 'a', n: name, la: 0, lo: -1, s: 'ancient_nerds', d: description, rf: [ref] },
    { id: 'b', n: 'Next', la: 2, lo: 0, s: 'lyra' },
  ])
  const csv = await (download.mock.calls[0][0] as Blob).text()
  expect(parseCSV(csv)).toEqual([
    { existing_id: 'a', name, lat: 0, lon: -1, description,
      reference_links: [{ url: ref.u, title: ref.t, domain: ref.d, link_type: ref.k }] },
    { existing_id: 'b', name: 'Next', lat: 2, lon: 0 },
  ])
})

it('rejects broken quoting instead of treating the next row as a new site', () => {
  expect(() => parseCSV('name,lat,lon,description\nHill,1,2,"line\nTemple,3,4,more')).toThrow(/quote/i)
})

it('keeps every row and character when unquoted fields hold an inch mark', () => {
  const rows = [
    ['Hill', 'a 5" blade'], ['Temple', 'plain'], ['Tomb', 'a 7" spear'], ['Fort', 'the "lower" gate'],
  ]
  const csv = (lines: string[][]) => ['name,description', ...lines.map(line => line.join(','))].join('\n')
  expect(parseCSV(csv(rows))).toEqual(rows.map(([name, description]) => ({ name, description })))
  expect(parseCSV(csv(rows.slice(0, 2)))).toEqual([
    { name: 'Hill', description: 'a 5" blade' }, { name: 'Temple', description: 'plain' },
  ])
})

it('reads a quoted field behind a space, with its comma, line break and inch mark', () => {
  expect(parseCSV('name, "description"\nHill, "a 5"" blade,\nbroken" \nTomb,""')).toEqual([
    { name: 'Hill', description: 'a 5" blade,\nbroken' }, { name: 'Tomb' },
  ])
})

it('distinguishes unchanged links and citations from actual metadata edits', () => {
  const citation = { n: 1, title: 'Source', url: 'https://example.org/b', domain: 'example.org' }
  const site = { id: 'a', n: 'Hill', la: 0, lo: 0, s: 'ancient_nerds', dc: [citation],
    rf: [{ u: 'https://example.org/a', t: 'Museum', d: 'example.org', k: 'museum' }] }
  const old = { name: 'Hill', description_citations: [citation],
    reference_links: [{ url: 'https://example.org/a', title: 'Museum', domain: 'example.org', link_type: 'museum' }] }
  const edit = { ...old, reference_links: [{ ...old.reference_links[0], quality: 'high' }] }
  const changedCitation = { ...old, description_citations: [{ ...citation, title: 'Edited' }] }
  const rows = previewUpload(parseJSON(JSON.stringify([old, site, edit, changedCitation])), [site], 'ancient_nerds')
  expect.soft(rows[0]._changedFields).toEqual([])
  expect.soft(rows[1]._status).toBe('update')
  expect.soft(rows[2]._changedFields).toEqual(['reference_links'])
  expect.soft(rows[3]._changedFields).toEqual(['description_citations'])
  expect(rows.map(hasUploadChanges)).toEqual([false, false, true, true])
})

it('preserves the actual data when coordinates are missing and flags partial pairs', () => {
  const [site, partial] = parseCSV('name,lat,lon\r\nHill,,\r\nTemple,,0\r\n')
  expect(site).toEqual({ name: 'Hill' })
  expect(partial).toMatchObject({ name: 'Temple', lon: 0, _status: 'error' })
  expect(partial.lat).toBeUndefined()
})

it('does not coerce missing API coordinates to zero', () => {
  const missing: number = JSON.parse('null')
  expect.soft(validCoordinatePair(missing, 0)).toBe(false)
  expect.soft(validCoordinatePair(0, missing)).toBe(false)
  expect(validCoordinatePair(0, 0)).toBe(true)
})

it.each([
  { lat: '4abc' }, { lon: 'Infinity' }, { lat: false }, { lon: [2, 4] }, { lat: 91 },
  { period_start: '1200 BCE' }, { confidence_score: '0.5x' }, { reference_links: '[invalid]' },
  { reference_links: [null] }, { reference_links: [{ title: 'No URL' }] }, { name: '' },
])('keeps invalid rows visible and uncommittable for %j', patch => {
  const rows = parseJSON(JSON.stringify([{ name: 'Hill', lat: 2, lon: 3, ...patch }]))
  expect(rows).toHaveLength(1)
  expect(rows[0]).toMatchObject({ _status: 'error', _error: expect.any(String) })
})

it('accepts valid citation arrays in both JSON formats, including GeoJSON with a .json extension', () => {
  const props = { name: 'Hill', description_citations: [{ n: 1, title: 'Museum', url: 'https://example.org/a', domain: 'example.org' }] }
  const site = { ...props, lat: 1, lon: 2 }
  const geo = JSON.stringify({ type: 'FeatureCollection', features: [
    { type: 'Feature', properties: props, geometry: { type: 'Point', coordinates: [2, 1] } },
  ] })
  expect(parseJSON(JSON.stringify({ sites: [site] }))).toEqual([site])
  expect(parseJSON(geo)).toEqual([site])
  expect(parseGeoJSON(geo)).toEqual([site])
})

it('marks a sixth reference as an error before a batch upload without limiting citations', () => {
  const links = Array.from({ length: 6 }, (_, index) => ({ url: 'https://example.org/' + index }))
  const site = { name: 'Hill', description_citations: links }
  const rows = parseJSON(JSON.stringify([
    { ...site, reference_links: links.slice(0, 5) },
    { ...site, reference_links: links },
  ]))
  expect(rows[0].reference_links).toHaveLength(5)
  expect(rows[0].description_citations).toHaveLength(6)
  expect(rows[1]).toMatchObject({ _status: 'error', _error: expect.stringMatching(/5.*reference/i) })
})
