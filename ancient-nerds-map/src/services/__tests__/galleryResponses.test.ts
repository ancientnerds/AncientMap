import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { fetchWebcams, haversineKm } from '../../data/webcams'
import { GEO } from '../../config/globeConstants'
import { fetchLocalImages, fetchWikipediaImages } from '../imageService'

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 503 })))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

it('does not take a failed answer for a site without exclusions', async () => {
  await expect(fetchLocalImages('site')).rejects.toThrow('503')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('does not treat a malformed local image response as permission to use live photos', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({}))
  await expect(fetchLocalImages('site')).rejects.toThrow(/images/)
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('keeps a local exclusion even if no pictures remain', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ images: [], excluded: ['removed.jpg'] }))
  await expect(fetchLocalImages('site')).resolves.toEqual({ images: [], excluded: ['removed.jpg'] })
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('answers null, which permits live images, only without local images and exclusions', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ images: [], excluded: [] }))
  await expect(fetchLocalImages('site')).resolves.toBeNull()
})

it('reports failures from Wikipedia search and article media', async () => {
  await expect(fetchWikipediaImages('Rome')).rejects.toThrow('503')
  await expect(fetchWikipediaImages('Rome', 'https://en.wikipedia.org/wiki/Rome')).rejects.toThrow('503')
})

it('rejects invalid Wikipedia payloads instead of reporting an empty gallery', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(Response.json({}))
  await expect(fetchWikipediaImages('Rome')).rejects.toThrow(/titles/)
  await expect(fetchWikipediaImages('Rome', 'https://en.wikipedia.org/wiki/Rome')).rejects.toThrow(/items/)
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
