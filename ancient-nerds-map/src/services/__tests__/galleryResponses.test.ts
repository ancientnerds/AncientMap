import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { fetchWebcams, haversineKm } from '../../data/webcams'
import { GEO } from '../../config/globeConstants'
import { fetchSiteImages } from '../imageService'

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 503 })))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

it('does not request unfiltered photos after losing access to site exclusions', async () => {
  await expect(fetchSiteImages('Rome', { siteId: 'site' })).rejects.toThrow('503')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('does not treat a malformed local image response as permission to use live photos', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({}))
  await expect(fetchSiteImages('Rome', { siteId: 'site' })).rejects.toThrow(/images/)
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('keeps a local exclusion even if no pictures remain', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ images: [], excluded: ['removed.jpg'] }))
  await expect(fetchSiteImages('Rome', { siteId: 'site' })).resolves.toMatchObject({
    wikipedia: [], excludedUrls: ['removed.jpg'],
  })
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('still requests live images when no local images or exclusions exist', async () => {
  vi.mocked(fetch)
    .mockResolvedValueOnce(Response.json({ images: [], excluded: [] }))
    .mockResolvedValueOnce(Response.json(['Rome', [], [], []]))
  await expect(fetchSiteImages('Rome', { siteId: 'site' })).resolves.toMatchObject({
    wikipedia: [], excludedUrls: [],
  })
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('reports failures from Wikipedia search and article media', async () => {
  await expect(fetchSiteImages('Rome')).rejects.toThrow('503')
  await expect(fetchSiteImages('Rome', { wikipediaUrl: 'https://en.wikipedia.org/wiki/Rome' }))
    .rejects.toThrow('503')
})

it('rejects invalid Wikipedia payloads instead of reporting an empty gallery', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(Response.json({}))
  await expect(fetchSiteImages('Rome')).rejects.toThrow(/titles/)
  await expect(fetchSiteImages('Rome', { wikipediaUrl: 'https://en.wikipedia.org/wiki/Rome' }))
    .rejects.toThrow(/items/)
})

it('does not treat a failed or malformed webcam list as a cached empty list', async () => {
  await expect(fetchWebcams()).rejects.toThrow('503')
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(Response.json([]))
  await expect(fetchWebcams()).rejects.toThrow(/webcam/i)
  await expect(fetchWebcams()).resolves.toEqual([])
  expect(fetch).toHaveBeenCalledTimes(3)
})

it('keeps the webcam distance finite for opposite points', () => {
  expect(haversineKm(8, 0, -8, 180)).toBeCloseTo(Math.PI * GEO.EARTH_RADIUS_KM, 5)
})
