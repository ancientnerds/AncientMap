import { expect, it } from 'vitest'
import type { SiteData } from '../../data/sites'
import type { EmpirePolygonData } from '../geometry'
import { DEFAULT_AGE_RANGE, filterSitesByAge, filterSitesByEmpires, periodToYear } from '../searchUtils'

it.each(['Undated', 'Unknown', '', 'HR'])('does not date a site marked "%s" to year zero', period => {
  expect(periodToYear(period)).toBeNull()
})

it('keeps the existing estimates for named periods on both sides of year zero', () => {
  expect(periodToYear('500 BC - 1 AD')).toBe(-250)
  expect(periodToYear('1 - 500 AD')).toBe(250)
})

const undated: SiteData = {
  id: 'a', title: 'Fort', sourceId: 'ancient_nerds', location: '', category: 'Fort',
  periodStart: null, period: 'Undated', coordinates: [0, 0], description: '',
}
const yearZero = { ...undated, id: 'b', periodStart: 0 }
const estimated = { ...undated, id: 'c', period: '500 BC - 1 AD' }
const sites = [undated, yearZero, estimated]

it('retains undated records with the age filter off and respects inclusive date boundaries when active', () => {
  expect(filterSitesByAge(sites, DEFAULT_AGE_RANGE)).toBe(sites)
  expect(filterSitesByAge(sites, [-250, 0])).toEqual([yearZero, estimated])
  expect(filterSitesByAge(sites, [0, 100])).toEqual([yearZero])
})

it('requires a date and a matching visible empire at that date', () => {
  const empire: EmpirePolygonData = {
    empireId: 'e', year: 10, bbox: [-1, -1, 1, 1],
    features: [{ geometry: { type: 'Polygon', coordinates: [
      [[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]],
    ] } }],
  }
  const outside: SiteData = { ...yearZero, id: 'd', coordinates: [10, 10] }
  const later = { ...yearZero, id: 'e', periodStart: 11 }
  const results = filterSitesByEmpires([...sites, outside, later], new Set(['e']), { e: 10 }, new Map([['e:10', empire]]))
  expect(results).toEqual([yearZero, estimated])
})
