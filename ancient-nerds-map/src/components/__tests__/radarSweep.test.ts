import { expect, it } from 'vitest'
import { sweepIndex, sweptIds, shouldSweep } from '../radarSweep'

it('matches a full scan including the dateline, ties, zero and both meridians', () => {
  const values = [-180, -90, -0.5, 0, 0.5, 90, 179.75, 180, 0.5]
  const index = sweepIndex(values.map((lon, i) => ({ lon, id: String(i) })))
  for (let frame = 0; frame < 720; frame++) {
    const low = (frame % 360) / 2
    const expected = values.flatMap((lon, i) => {
      const pos = (lon + 180) % 180
      return pos >= low && pos < low + 0.5 ? [String(i)] : []
    })
    expect(sweptIds(index, frame / 2, (frame + 1) / 2).sort()).toEqual(expected)
  }
  expect(sweptIds(index, 179.5, 180.5).sort()).toEqual(['0', '2', '3', '6', '7'])
})

it('honours reduced motion and pauses while the document or map is hidden', () => {
  expect(shouldSweep(true, false, false, true)).toBe(true)
  expect(shouldSweep(true, true, false, true)).toBe(false)
  expect(shouldSweep(true, false, true, true)).toBe(false)
  expect(shouldSweep(true, false, false, false)).toBe(false)
  expect(shouldSweep(false, false, false, true)).toBe(false)
})