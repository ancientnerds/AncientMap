import { useEffect, useState } from 'react'

export interface CurrentResearch {
  running: {
    question: string
    started_at: string | null
    elapsed_s: number | null
    sites_found: number
    llm_calls: number
    total_tokens: number
  } | null
  queued_batch: number
  last_published: { title: string; slug: string } | null
}

const POLL_MS = 30_000

/**
 * Live view of the permanent researcher (public endpoint, no auth).
 * The panel hides while no current answer is available.
 */
export function useCurrentResearch(): CurrentResearch | null {
  const [data, setData] = useState<CurrentResearch | null>(null)

  useEffect(() => {
    let active: AbortController | undefined
    const load = async () => {
      active?.abort()
      active = new AbortController()
      const { signal } = active
      try {
        const response = await fetch('/api/theo/research/current', { signal })
        const current = response.ok ? await response.json() : null
        if (!signal.aborted) setData(current)
      } catch {
        if (!signal.aborted) setData(null)
      }
    }
    load()
    const timer = setInterval(load, POLL_MS)
    return () => {
      active?.abort()
      clearInterval(timer)
    }
  }, [])

  return data
}
