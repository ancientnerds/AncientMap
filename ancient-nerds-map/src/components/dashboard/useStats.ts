import { useEffect, useState } from 'react'

export type Loaded<T> = { data: T | null; error: 'unauthorized' | 'failed' | null }

/**
 * One /api/stats/<path> resource, refreshed every minute. The an_stats cookie
 * travels with the request (same origin); a 401 means it expired while the
 * page was open — the page then shows the Discord entry again.
 */
export function useStats<T>(path: string, refreshMs = 60_000): Loaded<T> {
  const [state, set] = useState<Loaded<T>>({ data: null, error: null })
  useEffect(() => {
    let active: AbortController | undefined
    set({ data: null, error: null })
    const load = async () => {
      active?.abort()
      active = new AbortController()
      const { signal } = active
      try {
        const r = await fetch(`/api/stats/${path}`, { credentials: 'same-origin', signal })
        if (signal.aborted) return
        if (r.status === 401) return set({ data: null, error: 'unauthorized' })
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const data = await r.json()
        if (!data || typeof data !== 'object') throw new Error('Missing stats response')
        if (!signal.aborted) set({ data, error: null })
      } catch {
        if (!signal.aborted) {
          set(prev => prev.error === 'unauthorized' ? prev : { data: null, error: 'failed' })
        }
      }
    }
    load()
    const t = setInterval(load, refreshMs)
    return () => {
      active?.abort()
      clearInterval(t)
    }
  }, [path, refreshMs])
  return state
}
