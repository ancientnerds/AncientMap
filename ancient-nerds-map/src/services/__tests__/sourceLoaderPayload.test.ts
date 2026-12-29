import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { SITE_PAGE_LIMIT } from '../../data/compactSites'
import { SourceLoader } from '../SourceLoader'
import { fetchSourceSites } from '../sourcePages'

beforeEach(() => {
  const requestIdleCallback = (callback: () => void) => callback()
  vi.stubGlobal('window', { requestIdleCallback })
  vi.stubGlobal('requestIdleCallback', requestIdleCallback)
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('opt-in sources use the full /sites/all payload', () => {
  it('keeps the first site beyond the production page limit', async () => {
    const row = (index: number) => ({ id: String(index), s: 'large', n: 'Site', la: 10, lo: 30 })
    const first = Array.from({ length: SITE_PAGE_LIMIT }, (_, i) => row(i))
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ dataSource: 'postgres', sites: first }))
      .mockResolvedValueOnce(Response.json({ dataSource: 'postgres', sites: [row(SITE_PAGE_LIMIT)] }))
    const ids = await fetchSourceSites('large', site => site.id, { request: fetch })
    expect(ids).toHaveLength(SITE_PAGE_LIMIT + 1)
    expect(ids[SITE_PAGE_LIMIT]).toBe(String(SITE_PAGE_LIMIT))
    expect(String(vi.mocked(fetch).mock.calls[1][0])).toContain(`&skip=${SITE_PAGE_LIMIT}`)
  })

  it('keeps the original period, searchable text and card data', async () => {
    const site = {
      id: 'one', n: 'Entry', s: 'extra', la: 10, lo: 20, p: 0, pn: 'Dated', d: 'Full text',
      cd: 'Card text', u: 'https://example.org/site', i: 'img', c: 'Egypt',
      rf: [{ u: 'https://example.org', t: 'Ref', k: 'wiki', d: 'example.org' }],
    }
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ sites: [site] }))
    const onSourceLoaded = vi.fn()
    await SourceLoader.loadSources(['extra'], { onSourceLoaded })
    expect(onSourceLoaded).toHaveBeenCalledWith('extra', [expect.objectContaining({
      periodStart: 0, period: 'Dated', description: site.d, cardDescription: site.cd,
      image: site.i, sourceUrl: site.u, referenceLinks: site.rf,
    })])
  })

  it('rejects a response without a list and permits a retry with a real empty list', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ detail: 'maintenance' }))
      .mockResolvedValueOnce(Response.json({ sites: [] }))
    const callbacks = { onSourceLoaded: vi.fn(), onSourceError: vi.fn() }
    await SourceLoader.loadSources(['missing'], callbacks)
    expect(callbacks.onSourceLoaded).not.toHaveBeenCalled()
    expect(callbacks.onSourceError).toHaveBeenCalledWith('missing', expect.stringContaining('sites'))
    await SourceLoader.loadSources(['missing'], callbacks)
    expect(callbacks.onSourceLoaded).toHaveBeenCalledWith('missing', [])
  })
})
