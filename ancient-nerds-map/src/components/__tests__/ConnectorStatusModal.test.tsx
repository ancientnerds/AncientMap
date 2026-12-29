/** @vitest-environment jsdom */
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useConnectorStatus } from '../../hooks/useConnectorStatus'
import type { ConnectorsStatusResponse, ConnectorStatusType, SingleConnectorTestResponse } from '../../types/connectors'
import ConnectorStatusModal from '../ConnectorStatusModal'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let founder: boolean
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: founder ? { is_founder: true } : null, token: founder ? 'test-login' : null }),
}))
vi.mock('../../config', () => ({ config: { api: { baseUrl: 'https://auth.example.org/api' } } }))

let root: Root
const requests: {
  url: URL
  headers: Headers
  signal?: AbortSignal | null
  respond: (response: Response) => void
}[] = []

beforeEach(() => {
  founder = true
  root = createRoot(document.createElement('div'))
  // Deliberately allow an answer even if the caller cancelled while parsing it.
  vi.stubGlobal('fetch', (input: string, init?: RequestInit) => new Promise<Response>(respond => {
    requests.push({
      url: new URL(input, location.origin),
      headers: new Headers(init?.headers),
      signal: init?.signal,
      respond,
    })
  }))
})

afterEach(() => {
  act(() => root.unmount())
  requests.length = 0
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function snapshot(...statuses: ConnectorStatusType[]): ConnectorsStatusResponse {
  const summary = { total: statuses.length, ok: 0, error: 0, warning: 0, unavailable: 0, unknown: 0 }
  const connectors = statuses.map((status, i) => {
    summary[status]++
    return {
      connector_id: String(i), connector_name: `Museum ${i}`, category: 'museums', status,
      available: status !== 'unavailable', tabs: ['Photos'], base_url: null, last_ping: null,
      last_sync: null, error_message: null, item_count: null, response_time_ms: null,
    }
  })
  return { connectors, summary, checked_at: new Date().toISOString() }
}

function result(id: number, count: number): SingleConnectorTestResponse {
  return {
    connector_id: String(id),
    test_results: {
      stonehenge: {
        query_id: 'stonehenge', query_name: 'Stonehenge', result_count: count,
        sample_items: count ? [{ id: 'item', title: 'Stone', url: 'https://example.org/', thumbnail_url: null }] : [],
        response_time_ms: 10, error: null,
      },
    },
  }
}

async function reply(index: number, data: ConnectorsStatusResponse | SingleConnectorTestResponse) {
  await act(async () => requests[index].respond(Response.json(data)))
}

async function fail(index: number) {
  await act(async () => requests[index].respond(new Response(null, { status: 503, statusText: 'Unavailable' })))
}

const button = (selector: string, index = 0) => document.querySelectorAll<HTMLButtonElement>(selector)[index]
const row = (index = 0) => button('.run-test-btn', index)
const refresh = () => button('.refresh-btn')
const runAll = () => button('.run-tests-btn')
const click = (element: HTMLButtonElement) => act(() => element.click())
const error = () => document.querySelector('.connector-status-error')

async function open(...statuses: ConnectorStatusType[]) {
  act(() => root.render(<ConnectorStatusModal isOpen onClose={() => {}} />))
  await reply(0, snapshot(...statuses))
}

it('refreshes the public snapshot without requesting a founder-only live check', async () => {
  founder = false
  await open('ok')
  expect(runAll()).toBeUndefined()
  expect(row()).toBeUndefined()
  click(refresh())
  expect(requests[1].url.searchParams.has('check_live')).toBe(false)
  expect(requests[1].headers.has('Authorization')).toBe(false)
})

it('uses the verified founder session even without persistent storage and keeps the initial snapshot public', async () => {
  await open('ok')
  expect(requests[0].headers.has('Authorization')).toBe(false)
  click(refresh())
  expect(requests[1].url.searchParams.get('check_live')).toBe('true')
  await reply(1, snapshot('ok'))
  click(runAll())
  expect(requests[2].url.searchParams.get('include_tests')).toBe('true')
  await reply(2, snapshot('ok'))
  click(row())
  expect(requests[3].url.searchParams.get('run_tests_for')).toBe('0')
  for (const { url, headers } of requests.slice(1)) {
    expect.soft(headers.get('Authorization')).toBe('Bearer test-login')
    expect.soft(url.origin + url.pathname).toBe('https://auth.example.org/api/content/connectors/status')
  }
})

it('shows HTTP status without a reason phrase and clears it on a successful refresh', async () => {
  await open('ok')
  click(refresh())
  await act(async () => requests[1].respond(new Response(null, { status: 403 })))
  expect(error()?.textContent).toContain('403')
  click(refresh())
  await reply(2, snapshot('ok'))
  expect(error()).toBeNull()
})

it('clears the failed single test when retrying it', async () => {
  await open('ok')
  click(row())
  await fail(1)
  expect(error()?.textContent).toContain('Unavailable')
  click(row())
  expect(error()).toBeNull()
  await reply(2, result(0, 1))
  expect(error()).toBeNull()
  expect(document.querySelector('.test-ok')?.textContent).toBe('1')
})

it.each([0, 1])('keeps both row tests busy until their own replies, row %i finishes first', async first => {
  await open('ok', 'ok')
  click(row(0))
  click(row(1))
  expect(requests).toHaveLength(3)
  expect(row(0).disabled).toBe(true)
  expect(row(1).disabled).toBe(true)
  click(row(0))
  expect(requests).toHaveLength(3)
  await reply(first + 1, result(first, first + 1))
  expect(row(first).disabled).toBe(false)
  expect(row(1 - first).disabled).toBe(true)
  expect(refresh().disabled).toBe(true)
  expect(runAll().disabled).toBe(true)
  await reply(2 - first, result(1 - first, 2 - first))
  expect([...document.querySelectorAll('.test-ok')].map(td => td.textContent)).toEqual(['1', '2'])
})

it('keeps the mounted dialog and independent row results when hidden and reopened', async () => {
  const render = (isOpen: boolean) => act(() =>
    root.render(<ConnectorStatusModal isOpen={isOpen} onClose={() => render(false)} />))
  render(true)
  await reply(0, snapshot('ok', 'ok'))
  click(row(0))
  click(row(1))
  click(button('.connector-close-right'))
  expect(document.querySelector('.connector-status-modal')).toBeNull()
  await fail(1)
  render(true)
  expect(requests).toHaveLength(3)
  expect(row(0).disabled).toBe(false)
  expect(row(1).disabled).toBe(true)
  await reply(2, result(1, 2))
  expect(error()?.textContent).toContain('Unavailable')
  expect(document.querySelector('.test-ok')?.textContent).toBe('2')
})

it.each([['refresh', refresh], ['all tests', runAll]] as const)('prevents %s from racing a row test', async (_, action) => {
  await open('ok')
  click(action())
  expect(row().disabled).toBe(true)
  click(row())
  expect(requests).toHaveLength(2)
  await reply(1, snapshot('ok'))
  click(row())
  expect(action().disabled).toBe(true)
  click(action())
  expect(requests).toHaveLength(3)
  await reply(2, result(0, 1))
  expect(action().disabled).toBe(false)
})

it('can clear the unknown filter after the server finishes warming its cache', async () => {
  await open('unknown', 'unavailable')
  const filter = () => button('.summary-item.unknown')
  click(filter())
  click(refresh())
  await reply(1, snapshot('ok', 'unavailable'))
  expect(filter()).toBeDefined()
  click(filter())
  expect(document.querySelector('.connector-name')?.textContent).toContain('Museum 0')
  expect(row(1).disabled).toBe(true)
})

it('does not leave an empty expanded row when a new test has no samples', async () => {
  await open('ok')
  click(row())
  await reply(1, result(0, 1))
  click(button('.expand-btn'))
  expect(document.querySelector('.sample-title')?.textContent).toBe('Stone')
  click(row())
  await reply(2, result(0, 0))
  expect(document.querySelector('.expanded-row')).toBeNull()
  expect(document.querySelector('tr.expanded')).toBeNull()
})

const interval = 300_000
let status: ReturnType<typeof useConnectorStatus>
function GlobeIndicator() {
  status = useConnectorStatus(interval)
  return null
}

it('ignores a slow poll arriving after its successor', async () => {
  vi.useFakeTimers()
  act(() => root.render(<GlobeIndicator />))
  act(() => vi.advanceTimersByTime(interval))
  await reply(1, snapshot('ok'))
  await reply(0, snapshot('error'))
  expect(status.summary.ok).toBe(1)
})

it('does not finish a newer poll or show the stale error when the old poll fails', async () => {
  vi.useFakeTimers()
  act(() => root.render(<GlobeIndicator />))
  act(() => vi.advanceTimersByTime(interval))
  await fail(0)
  expect(status.loading).toBe(true)
  await reply(1, snapshot('ok'))
  expect(status.error).toBeNull()
})

it('ignores the first mount after StrictMode cleans it up', async () => {
  act(() => root.render(<StrictMode><GlobeIndicator /></StrictMode>))
  expect(requests[0].signal?.aborted).toBe(true)
  await reply(1, snapshot('ok'))
  await fail(0)
  expect(status.error).toBeNull()
})
