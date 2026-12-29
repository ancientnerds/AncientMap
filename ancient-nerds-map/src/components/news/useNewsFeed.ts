import { useCallback, useEffect, useRef, useState } from 'react'
import { config } from '../../config'
import { DataStore } from '../../data/DataStore'
import { readPreference, savePreference } from '../lyra/preferences'
import type { NewsFeedResponse } from '../../types/news'

type FeedRequest = { state: 'loading' | 'ready' } | { state: 'failed'; page: number; message: string }

const HEADLINES_KEY = 'stories_headlines_only'

/** One request at a time for the globe panel and the full Stories page.
 *  A filter change or refresh supersedes pagination as well as the first load. */
export function useNewsFeed(pageSize: number, filters = '') {
  const [data, setData] = useState<NewsFeedResponse | null>(null)
  const [request, setRequest] = useState<FeedRequest>({ state: 'loading' })
  const [headlinesOnly, setHeadlinesOnly] = useState(() => readPreference(HEADLINES_KEY, false))
  const active = useRef<AbortController | null>(null)
  const [sourceError, setSourceError] = useState(false)

  // Source display names are optional for reading the stories themselves.
  useEffect(() => {
    let mounted = true
    DataStore.loadSources().catch(() => { if (mounted) setSourceError(true) })
    return () => { mounted = false }
  }, [])

  const fetchPage = useCallback(async (pageNum: number) => {
    active.current?.abort()
    const controller = new AbortController()
    active.current = controller
    const { signal } = controller
    setRequest({ state: 'loading' })
    const params = new URLSearchParams(filters)
    params.set('page', String(pageNum))
    params.set('page_size', String(pageSize))
    params.set('include_speculative', 'true')
    try {
      const resp = await fetch(`${config.api.baseUrl}/news/feed?${params}`, { signal })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const next: NewsFeedResponse = await resp.json()
      if (signal.aborted) return false
      if (!Array.isArray(next?.items)) throw new Error('Missing stories in feed response')
      setData(prev => {
        if (pageNum === 1 || !prev) return next
        // Page boundaries shift when new items arrive between requests.
        const seen = new Set(prev.items.map(i => i.id))
        return { ...next, items: [...prev.items, ...next.items.filter(i => !seen.has(i.id))] }
      })
      setRequest({ state: 'ready' })
      return true
    } catch (e) {
      if (!signal.aborted) setRequest({ state: 'failed', page: pageNum, message: e instanceof Error ? e.message : 'Failed to load stories' })
      return false
    }
  }, [pageSize, filters])

  useEffect(() => {
    setData(null)
    void fetchPage(1)
    return () => active.current?.abort()
  }, [fetchPage])

  /** Asks for the page that failed. The first page would drop the stories loaded after it. */
  const retry = () => { if (request.state === 'failed') void fetchPage(request.page) }

  const toggleHeadlines = () => {
    savePreference(HEADLINES_KEY, !headlinesOnly)
    setHeadlinesOnly(!headlinesOnly)
  }

  return {
    items: data?.items ?? [], page: data?.page, hasMore: data?.has_more, totalCount: data?.total_count,
    loading: request.state === 'loading', error: request.state === 'failed' ? request.message : null,
    fetchPage, retry, headlinesOnly, toggleHeadlines, sourceError,
  }
}
