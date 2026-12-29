/**
 * Hook for fetching and managing connector status
 */

import { useState, useEffect, useCallback, useRef } from 'react'
import { config } from '../config'
import { authHeaders } from '../utils/cardApi'
import type {
  ConnectorsStatusResponse,
  StatusSummary,
  QueryTestResult,
  SingleConnectorTestResponse,
} from '../types/connectors'

// API base URL - uses environment variable or relative path (same pattern as contentService)
const API_BASE = import.meta.env.VITE_API_URL || '/api'

interface UseConnectorStatusResult {
  data: ConnectorsStatusResponse | null
  summary: StatusSummary
  loading: boolean
  error: string | null
  refresh: (checkLive?: boolean) => Promise<void>
  lastChecked: Date | null
  // Test-related methods
  runAllTests: () => Promise<void>
  runSingleTest: (connectorId: string) => Promise<Record<string, QueryTestResult> | null>
  testingConnectorId: string | null
  testingConnectorIds: readonly string[]
  runningTests: boolean
}

const defaultSummary: StatusSummary = {
  total: 0,
  ok: 0,
  warning: 0,
  error: 0,
  unknown: 0,
  unavailable: 0,
}

type Check = 'cached' | 'live' | 'all'
type Activity =
  | { kind: 'checking'; check: Check }
  | { kind: 'ready'; testing: string[]; error: string | null }

const idle = { kind: 'ready', testing: [], error: null } satisfies Activity

// Cached status is public. Only send credentials to the API used by AuthProvider.
function requestStatus(check: Check, token: string | null, signal: AbortSignal): Promise<ConnectorsStatusResponse>
function requestStatus(check: { connectorId: string }, token: string | null, signal?: AbortSignal): Promise<SingleConnectorTestResponse>
async function requestStatus(check: Check | { connectorId: string }, token: string | null, signal?: AbortSignal) {
  const base = check === 'cached' ? API_BASE : config.api.baseUrl
  const url = new URL(`${base}/content/connectors/status`, window.location.origin)
  let action = 'fetch connector status'
  if (typeof check === 'object') {
    action = `run tests for ${check.connectorId}`
    url.searchParams.set('run_tests_for', check.connectorId)
    url.searchParams.set('timeout', '30')
  } else if (check !== 'cached') {
    url.searchParams.set('check_live', 'true')
    if (check === 'all') {
      action = 'run connector tests'
      url.searchParams.set('include_tests', 'true')
      url.searchParams.set('timeout', '60')
    }
  }
  const headers = check === 'cached' ? {} : authHeaders(token)
  const response = await fetch(url.toString(), {
    headers: { Accept: 'application/json', ...headers },
    signal,
  })
  if (!response.ok) {
    throw new Error(`Failed to ${action}: ${response.status} ${response.statusText}`.trimEnd())
  }
  return response.json()
}

function errorMessage(err: unknown) {
  return err instanceof Error ? err.message : 'Unknown error'
}

export function useConnectorStatus(
  autoRefreshInterval?: number,  // in ms, e.g., 300000 for 5 minutes
  founderToken: string | null = null,
): UseConnectorStatusResult {
  const [data, setData] = useState<ConnectorsStatusResponse | null>(null)
  const [lastChecked, setLastChecked] = useState<Date | null>(null)
  const [activity, setActivity] = useState<Activity>(idle)
  const tableRequest = useRef<AbortController>()

  // A full check replaces the table. Row tests belong to that table until the
  // next check or unmount, even if a response was already being decoded.
  const load = useCallback(async (check: Check, token: string | null = null) => {
    tableRequest.current?.abort()
    tableRequest.current = new AbortController()
    const { signal } = tableRequest.current
    setActivity({ kind: 'checking', check })

    try {
      const result = await requestStatus(check, token, signal)
      if (signal.aborted) return
      setData(result)
      setLastChecked(new Date())
      setActivity(idle)
    } catch (err) {
      if (!signal.aborted) setActivity({ ...idle, error: errorMessage(err) })
    }
  }, [])

  const fetchStatus = useCallback((checkLive = false) =>
    checkLive ? load('live', founderToken) : load('cached'), [load, founderToken])
  const runAllTests = useCallback(() => load('all', founderToken), [load, founderToken])

  // Run tests for a single connector
  const runSingleTest = useCallback(async (connectorId: string): Promise<Record<string, QueryTestResult> | null> => {
    const signal = tableRequest.current?.signal
    setActivity(prev => prev.kind === 'ready'
      ? { ...prev, testing: [...prev.testing, connectorId], error: null }
      : prev)
    let failure: string | null = null

    try {
      const result = await requestStatus({ connectorId }, founderToken, signal)
      if (signal?.aborted) return null

      // Update single connector in state
      setData(prev => {
        if (!prev) return prev
        return {
          ...prev,
          connectors: prev.connectors.map(c =>
            c.connector_id === connectorId
              ? { ...c, test_results: result.test_results }
              : c
          ),
        }
      })

      return result.test_results
    } catch (err) {
      failure = errorMessage(err)
      return null
    } finally {
      if (!signal?.aborted) {
        setActivity(prev => prev.kind === 'ready'
          ? { ...prev, testing: prev.testing.filter(id => id !== connectorId), error: failure ?? prev.error }
          : prev)
      }
    }
  }, [founderToken])

  // Initial fetch
  useEffect(() => {
    load('cached')
    return () => tableRequest.current?.abort()
  }, [load])

  // Auto-refresh if interval provided
  useEffect(() => {
    if (!autoRefreshInterval) return

    const interval = setInterval(() => {
      load('cached')
    }, autoRefreshInterval)

    return () => clearInterval(interval)
  }, [autoRefreshInterval, load])

  const testingConnectorIds = activity.kind === 'ready' ? activity.testing : []
  return {
    data,
    summary: data?.summary ?? defaultSummary,
    loading: activity.kind === 'checking',
    error: activity.kind === 'ready' ? activity.error : null,
    refresh: fetchStatus,
    lastChecked,
    runAllTests,
    runSingleTest,
    testingConnectorId: testingConnectorIds[testingConnectorIds.length - 1] ?? null,
    testingConnectorIds,
    runningTests: activity.kind === 'checking' && activity.check === 'all',
  }
}

/**
 * Determine LED class based on status summary
 */
export function getConnectorsLedClass(summary: StatusSummary): string {
  if (summary.total === 0) {
    return 'unknown'
  }
  // Count active connectors (excluding unavailable ones)
  const activeTotal = summary.total - (summary.unavailable || 0)
  if (activeTotal === 0) {
    return 'unknown'  // All connectors are unavailable
  }
  if (summary.error === activeTotal) {
    return 'error'
  }
  if (summary.ok === activeTotal || summary.ok + (summary.unavailable || 0) === summary.total) {
    return 'connected'  // All active connectors are OK
  }
  if (summary.error > 0 || summary.warning > 0) {
    return 'warning'
  }
  if (summary.unknown === activeTotal) {
    return 'unknown'
  }
  return 'connected'
}

/**
 * Format relative time for display
 */
export function formatRelativeTime(isoString: string | null): string {
  if (!isoString) return 'Never'

  const date = new Date(isoString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffSeconds = Math.floor(diffMs / 1000)
  const diffMinutes = Math.floor(diffSeconds / 60)
  const diffHours = Math.floor(diffMinutes / 60)
  const diffDays = Math.floor(diffHours / 24)

  if (diffSeconds < 60) return 'Just now'
  if (diffMinutes < 60) return `${diffMinutes}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  return `${diffDays}d ago`
}

/**
 * Format response time for display
 */
export function formatResponseTime(ms: number | null): string {
  if (ms === null) return '-'
  if (ms < 1000) return `${Math.round(ms)}ms`
  return `${(ms / 1000).toFixed(1)}s`
}
