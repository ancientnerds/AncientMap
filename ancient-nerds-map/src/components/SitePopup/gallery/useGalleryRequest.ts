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
 */
export function useGalleryRequest<T>(load: Request<T> | null): Result<T> {
  const [result, setResult] = useState<Result<T> & { request: Request<T> }>()

  useEffect(() => {
    if (!load) {
      setResult(undefined)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    load(signal).then(
      data => { if (!signal.aborted) setResult({ request: load, status: 'ready', data }) },
      () => { if (!signal.aborted) setResult({ request: load, status: 'failed' }) },
    )
    return () => controller.abort()
  }, [load])

  if (!load) return idle
  return result?.request === load ? result : loading
}
