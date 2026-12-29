import { useEffect, useState } from 'react'

type Request<T> = (signal: AbortSignal) => Promise<T>
type Result<T> =
  | { status: 'idle' | 'loading' | 'failed'; data?: undefined }
  | { status: 'ready'; data: T }

export type GalleryStatus = Result<unknown>['status']

const idle = { status: 'idle' } as const
const loading = { status: 'loading' } as const

/** The request callback identifies the current site, filters and period.
 * Results from abandoned requests must never appear under a new selection.
 * Offline starts no request, but what the current one has loaded stays.
 */
export function useGalleryRequest<T>(load: Request<T> | null, isOffline: boolean): Result<T> {
  const [result, setResult] = useState<Result<T> & { request: Request<T> }>()
  const current = result?.request === load ? result : undefined
  const isReady = current?.status === 'ready'

  useEffect(() => {
    if (!load || isReady) return
    if (isOffline) {
      // A failure does not outlast the outage. The request starts anew after it.
      setResult(undefined)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    load(signal).then(
      data => { if (!signal.aborted) setResult({ request: load, status: 'ready', data }) },
      error => {
        if (signal.aborted) return
        console.warn('Popup content unavailable:', error)
        setResult({ request: load, status: 'failed' })
      },
    )
    return () => controller.abort()
  }, [load, isOffline, isReady])

  if (current) return current
  return load && !isOffline ? loading : idle
}
