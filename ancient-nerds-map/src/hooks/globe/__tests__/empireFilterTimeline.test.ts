import { expect, it } from 'vitest'
import { notifyVisibleEmpires } from '../useEmpireBorders'
import type { EmpirePolygonData } from '../../../utils/geometry'
import { retainSelectedEmpires } from '../../../utils/searchUtils'

it('keeps a loaded polygon when the timeline temporarily hides an empire and releases it on deselection', () => {
  const selected = new Set(['egyptian'])
  const metadata = new Map([['egyptian', { startYear: -500, endYear: 0, defaultYear: -500 }]])
  const polygon: EmpirePolygonData = { empireId: 'egyptian', year: 0, bbox: [0, 0, 1, 1], features: [] }
  const initial = new Map([['egyptian:0', polygon]])
  let cached = initial
  let visible = new Set<string>()
  const notify = (ids: Set<string>, enabled = ids) => {
    visible = ids
    cached = retainSelectedEmpires(cached, enabled)
  }
  notifyVisibleEmpires(selected, 1, metadata, notify)
  expect(visible.size).toBe(0)
  notifyVisibleEmpires(selected, 0, metadata, notify)
  expect(visible).toEqual(selected)
  expect(cached.get('egyptian:0')).toBe(polygon)
  notifyVisibleEmpires(new Set(), undefined, metadata, notify)
  expect(cached.size).toBe(0)
  expect(initial.size).toBe(1)
})
