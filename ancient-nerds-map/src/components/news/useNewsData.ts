import { useCallback, useEffect, useState } from 'react'
import { config } from '../../config'

type NewsData<T> =
  | { state: 'loading'; data: null }
  // After a failed reload: what the same path answered before.
  | { state: 'failed'; data: T | null }
  | { state: 'ready'; data: T }

/** Stats, filters and Lyra's profile load independently of the feed. */
export function useNewsData<T>(path: string, valid?: (data: T) => boolean) {
  const [result, setResult] = useState<NewsData<T> & { path: string }>({ path, state: 'loading', data: null })
  const [attempt, setAttempt] = useState(0)
  const reload = useCallback(() => setAttempt(n => n + 1), [])
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    fetch(config.api.baseUrl + path, { signal })
      .then(resp => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        return resp.json()
      })
      .then(data => {
        if (data == null || (valid && !valid(data))) throw new Error('Invalid response')
        if (!signal.aborted) setResult({ path, state: 'ready', data })
      })
      .catch(() => {
        if (!signal.aborted) setResult(prev => ({ path, state: 'failed', data: prev.path === path ? prev.data : null }))
      })
    return () => controller.abort()
  }, [path, attempt, valid])
  const current: NewsData<T> = result.path === path ? result : { state: 'loading', data: null }
  return { ...current, reload }
}
