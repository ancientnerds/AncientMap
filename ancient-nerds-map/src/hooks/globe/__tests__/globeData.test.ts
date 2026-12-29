import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { loadEmpireTimeline, loadGlobeSite } from '../globeData'
import { offlineFetch } from '../../../services/OfflineFetch'

vi.mock('../../../services/OfflineFetch', async importOriginal => ({
  ...await importOriginal<typeof import('../../../services/OfflineFetch')>(),
  offlineFetch: vi.fn(),
}))
const request = vi.mocked(offlineFetch)
beforeEach(() => { vi.stubGlobal('fetch', request) })
afterEach(() => {
  request.mockReset()
  vi.unstubAllGlobals()
})

const dates = { id: 'egyptian', startYear: -200, endYear: 200, defaultYear: 0 }

it.each([
  ['focus', () => loadGlobeSite('site')],
  ['timeline', () => loadEmpireTimeline()],
] as const)('reports HTTP, bad JSON and network failures to the %s caller', async (_, load) => {
  request.mockResolvedValueOnce(Response.json({ empires: { Africa: [dates] } }, { status: 503 }))
  await expect(load()).rejects.toThrow('HTTP 503')
  request.mockResolvedValueOnce(new Response('invalid'))
  await expect(load()).rejects.toThrow()
  request.mockRejectedValueOnce(new Error('not cached'))
  await expect(load()).rejects.toThrow('not cached')
})

it('rejects a site error payload instead of moving the camera to a missing location', async () => {
  request.mockResolvedValueOnce(Response.json({ error: 'unavailable' }))
  await expect(loadGlobeSite('site')).rejects.toThrow()
})

it('rejects incomplete timeline dates', async () => {
  request.mockResolvedValueOnce(Response.json({ empires: { Africa: [{ id: 'egyptian' }] } }))
  await expect(loadEmpireTimeline()).rejects.toThrow()
})

it('preserves a valid zero coordinate and timeline year', async () => {
  request.mockResolvedValueOnce(Response.json({ id: 'site', name: 'Site', lat: 0, lon: 12, sourceId: 'source' }))
    .mockResolvedValueOnce(Response.json({ empires: { Africa: [dates] } }))
  expect((await loadGlobeSite('site'))?.coordinates).toEqual([12, 0])
  expect((await loadEmpireTimeline())?.get(dates.id)?.defaultYear).toBe(0)
})
