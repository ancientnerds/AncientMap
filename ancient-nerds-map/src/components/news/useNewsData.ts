import { useCallback, useEffect, useState } from 'react'
import { config } from '../../config'

type NewsData<T> =
  | { state: 'loading' | 'failed'; data: null }
  | { state: 'ready'; data: T }

/** Stats, filters and Lyra's profile load independently of the feed. */
export function useNewsData<T>(path: string, valid?: (data: T) => boolean) {
  const [result, setResult] = useState<NewsData<T>>({ state: 'loading', data: null })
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
        if (!signal.aborted) setResult({ state: 'ready', data })
      })
      .catch(() => {
        if (!signal.aborted) setResult({ state: 'failed', data: null })
      })
    return () => controller.abort()
  }, [path, attempt, valid])
  return { ...result, reload }
}
