import { describe, expect, it } from 'vitest'

import { parseApiSites } from '../apiSites'
import { normalizeSiteType } from '../sites'

const row = { id: 'one', n: 'Entry', s: 'extra', la: 10, lo: 20, p: 0, pn: 'Dated', t: 'rock_art', cd: 'Card' }

describe('search and random compact rows', () => {
  it('uses the same category as the local filters and preserves an explicit period and year zero', () => {
    const [site] = parseApiSites({ sites: [row] })
    expect(site).toMatchObject({
      id: row.id, title: row.n, coordinates: [20, 10], sourceId: row.s, category: normalizeSiteType(row.t),
      periodStart: 0, period: 'Dated', cardDescription: 'Card',
    })
  })

  it('distinguishes no matches from a missing result list', () => {
    expect(parseApiSites({ sites: [] })).toEqual([])
    expect(() => parseApiSites({})).toThrow('sites')
  })
})
