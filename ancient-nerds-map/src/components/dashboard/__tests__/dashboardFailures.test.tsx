/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import DashboardPage from '../../../pages/DashboardPage'
import { Attention } from '../Attention'
import { collapsePairs, FeedbackInbox, target } from '../FeedbackInbox'
import { Status } from '../Panel'
import { ServerLoad } from '../ServerLoad'
import type { FeedbackItem } from '../types'
import { useStats } from '../useStats'

let host: HTMLDivElement
let root: Root
const request = vi.fn<() => Promise<Response>>()

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', request)
  request.mockReset()
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function Sample() {
  const state = useStats<{ count: number }>('test', 50)
  return state.data ? <span>{state.data.count}</span> : <Status state={state} />
}

async function refresh() {
  await act(async () => { vi.advanceTimersByTime(50) })
}

it.each([
  ['network error', async () => { throw new Error('offline') }],
  ['invalid JSON', async () => new Response('<html>')],
  ['null response', async () => Response.json(null)],
] as const)('reports a %s during refresh and recovers on the next poll', async (_, fail) => {
  request.mockResolvedValueOnce(Response.json({ count: 8 }))
    .mockImplementationOnce(fail)
    .mockResolvedValueOnce(Response.json({ count: 11 }))
  await act(async () => root.render(<Sample />))
  expect(host.textContent).toBe('8')
  await refresh()
  expect(host.textContent).toContain('Data unavailable')
  await refresh()
  expect(host.textContent).toBe('11')
})

it('rejects a stale response body after a later poll reported session expiry', async () => {
  let release!: () => void
  const body = new Promise<void>(resolve => { release = resolve })
  const slow = Response.json({})
  slow.json = async () => { await body; return { count: 8 } }
  request.mockResolvedValueOnce(slow).mockResolvedValueOnce(new Response(null, { status: 401 }))
  await act(async () => root.render(<Sample />))
  await refresh()
  await act(async () => release())
  expect(host.textContent).toContain('Session expired')
})

it('does not tell founders the obsolete session lifetime', async () => {
  request.mockImplementation(async () => new Response(null, { status: 401 }))
  await act(async () => root.render(<DashboardPage />))
  expect(host.textContent).toContain('Session expired')
  expect(host.textContent).not.toContain('twelve hours')
})

const failed = { data: null, error: 'failed' } as const
const pending = { data: null, error: null }

it('reports failed checks even when another query found no problems', () => {
  const html = renderToString(<Attention problems={{ data: { problems: [] }, error: null }}
    content={failed} globe={failed} search={failed} vitals={failed} server={failed} />)
  expect(html).toContain('Data unavailable')
  expect(html).not.toContain('Nothing needs attention')
})

it('does not give the all clear while checks are pending', () => {
  const html = renderToString(<Attention problems={{ data: { problems: [] }, error: null }}
    content={pending} globe={pending} search={pending} vitals={pending} server={pending} />)
  expect(html).toContain('Loading')
  expect(html).not.toContain('Nothing needs attention')
})

it('shows missing checks alongside real findings', () => {
  const html = renderToString(<Attention problems={{ data: { problems: [{
    kind: 'js_error', label: 'failure', detail: '3 visitors', score: 9, at: null, last: null,
  }] }, error: null }} content={failed} globe={failed} search={failed} vitals={failed} server={failed} />)
  expect(html).toContain('3 visitors')
  expect(html).toContain('Data unavailable')
})

it('distinguishes an empty sample log from a populated report', () => {
  const html = renderToString(<ServerLoad state={{ data: { log_reason: null, report: {
    now: null, days: [], silent: true,
    levels: { disk: 'ok', memory: 'ok', cpu: 'ok' },
    limits: { disk: [70, 90], memory: [70, 90], cpu: [70, 90] },
  } }, error: null }} />)
  expect(html).toContain('No server load samples')
})

const vote: FeedbackItem = {
  created_at: '2026-10-10T01:00:00Z', url_path: 'search.html', prompt: 'search_empty',
  answer: 'no', text: null, site: null, country: null, paper: null, journal: null, story: null,
}

it('links a feedback path without a leading slash to the main site', () => {
  expect(target(vote).href).toBe('https://ancientnerds.com/search.html')
})

it('does not describe the all-time feedback query as a thirty-day window', () => {
  const html = renderToString(<FeedbackInbox state={{ data: { items: [] }, error: null }} />)
  expect(html).not.toContain('30 days')
})

it('counts two votes and one follow-up comment as two responses', () => {
  const bare = { ...vote, created_at: '2026-10-10T01:00:10Z' }
  const comment = { ...vote, text: 'Missing site', created_at: '2026-10-10T01:00:20Z' }
  expect(collapsePairs([comment, bare, vote])).toEqual([comment, vote])
})

it('keeps a bare vote cast after a comment', () => {
  const comment = { ...vote, text: 'Missing site', created_at: '2026-10-10T00:59:50Z' }
  expect(collapsePairs([vote, comment])).toEqual([vote, comment])
})
