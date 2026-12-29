import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DataStoreClass } from '../DataStore'
import { OfflineStorage } from '../../services/OfflineStorage'

beforeEach(() => {
  vi.stubGlobal('navigator', { onLine: true })
  vi.spyOn(OfflineStorage, 'isOfflineEnabled').mockResolvedValue(false)
  vi.stubGlobal('fetch', vi.fn(async (input: string) => Response.json(input.includes('/sources/')
    ? { sources: [{ id: 'first', name: 'First', count: 0, priority: 0, enabledByDefault: true }] }
    : { count: 0, sites: [] })))
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('source metadata', () => {
  it('reports an HTTP failure when only the registry is requested', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 503 }))
    const store = new DataStoreClass()
    await expect(store.loadSources()).rejects.toThrow('HTTP 503')
    expect(store.getSources()).toEqual([])
  })

  it.each(['initialize', 'loadSources'] as const)('rejects a malformed source list on %s', async method => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ sources: 'unavailable' }))
    const store = new DataStoreClass()
    await expect(store[method]()).rejects.toThrow(/sources/i)
    expect(store.getSources()).toEqual([])
  })

  it('keeps the static site visible when the registry request fails', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
    await expect(new DataStoreClass().interactiveAllowed()).resolves.toBe(false)
  })

  it('does not open the interactive popup with a registry entry that has no source ID', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(Response.json({ sources: [{ id: 'first' }, {}] }))
    const store = new DataStoreClass()
    await expect(store.interactiveAllowed()).resolves.toBe(false)
    expect(store.getSources()).toEqual([])
  })

  it.each(['initialize', 'loadSources'] as const)('keeps priority zero on %s', async method => {
    const store = new DataStoreClass()
    await store[method]()
    expect(store.getSource('first')?.priority).toBe(0)
  })

  it('never labels a response without a data source as JSON', async () => {
    const store = new DataStoreClass()
    await store.initialize()
    expect(store.getDataSource()).toBe('')
  })

  it('identifies a pinned JSON snapshot as static data, not an offline cache', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ sources: [] }))
      .mockResolvedValueOnce(Response.json({ dataSource: 'snapshot', sites: [] }))
    const store = new DataStoreClass()
    await store.initialize()
    expect(store.getDataSource()).toBe('json')
  })
})
