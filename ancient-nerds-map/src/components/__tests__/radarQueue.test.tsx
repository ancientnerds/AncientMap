// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { filterReviews, type ReviewCase } from '../radarQueue'

it('compares aliases across pages and separates conflicts, decisions and ready reviews', () => {
  const cases = Array.from({length: 80}, (_,i) => ({
    id: String(i), name: 'Site '+i, aliases: [], status:'new',kind:'proposal', ready:true, related:[],
  } as unknown as ReviewCase))
  cases[76] = { ...cases[76], aliases:['Málaga'], conflict:true, ready:false, related:['2'] }
  cases[77] = { ...cases[77], status:'dismissed', ready:false }
  expect(filterReviews(cases,'review','malaga').map(c=>c.id)).toEqual(['76'])
  expect(filterReviews(cases,'duplicates','')).toHaveLength(1)
  expect(filterReviews(cases,'conflicts','')).toHaveLength(1)
  expect(filterReviews(cases,'ready','')).toHaveLength(78)
  expect(filterReviews(cases,'rejected','')).toHaveLength(1)
  expect(filterReviews(cases,'all','')).toHaveLength(80)
})
