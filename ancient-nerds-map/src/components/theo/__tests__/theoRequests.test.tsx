/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../../../contexts/AuthContext'
import { storeAuthToken } from '../../../contexts/authToken'
import TheoResearchLive from '../TheoResearchLive'
import TheoReportOverlay from '../TheoReportOverlay'
import TheoWordpadEditor from '../TheoWordpadEditor'

vi.mock('../WordpadBlock', () => ({ default: () => null }))
vi.mock('../WordpadToolbar', () => ({ default: () => null }))
vi.mock('../../NervLoadingBar', () => ({
  NervLoadingBar: ({ label }: { label: string }) => <span>{label}</span>,
}))

let root: Root
const request = vi.fn()

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', (url: string, opts?: RequestInit) =>
    url.endsWith('/auth/me') ? Promise.resolve(Response.json({ username: 'visitor' })) : request(url, opts))
  storeAuthToken('test')
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  storeAuthToken(null)
  request.mockReset()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function render(child: React.ReactNode) {
  await act(async () => root.render(<AuthProvider>{child}</AuthProvider>))
}

function live(startedAt?: string) {
  return <TheoResearchLive requestId="item" question="Petra" onClose={vi.fn()} startedAt={startedAt} />
}

it.each(['done', 'error', 'timeout'])('stops reconnecting after a terminal %s event', async type => {
  request.mockImplementation(async () => new Response('event: ' + type + '\ndata: {"type":"' + type + '","status":"researched"}\n\n'))
  await render(live())
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(request).toHaveBeenCalledOnce()
  expect(document.body.textContent).not.toContain('Connecting to research stream')
})

it('surfaces a rejected live connection and stops the running indicator', async () => {
  request.mockResolvedValue(new Response(null, { status: 403 }))
  await render(live())
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/unavailable|403/i)
  expect(document.querySelector('.theo-hb-led--alive')).toBeNull()
})

it('reports a lost stream when reconnect attempts run out', async () => {
  request.mockImplementation(async () => new Response(''))
  await render(live())
  await act(async () => { await vi.advanceTimersByTimeAsync(63000) })
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/unavailable|disconnected/i)
})

it('does not reconnect after closing during the retry delay', async () => {
  request.mockImplementation(async () => new Response(''))
  await render(live())
  await render(null)
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(request).toHaveBeenCalledOnce()
})

it('skips the replayed prefix when an interrupted run reconnects', async () => {
  const prefix = 'event: token\ndata: {"type":"token","content":"Petra " }\n\n'
  request.mockResolvedValueOnce(new Response(prefix)).mockResolvedValueOnce(new Response(
    prefix + 'event: token\ndata: {"type":"token","content":"report"}\n\nevent: done\ndata: {"type":"done"}\n\n',
  ))
  await render(live())
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(document.querySelector('.theo-live-body')?.textContent).toBe('Petra report')
})

it('distinguishes malformed updates from a complete run', async () => {
  request.mockResolvedValue(new Response('event: token\ndata: {\n\nevent: done\ndata: {"type":"done"}\n\n'))
  await render(live())
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/invalid|unavailable/i)
  expect(document.querySelector('.theo-live-progress')?.textContent).not.toContain('COMPLETE')
})

it('respects the UTC offset on a research start time', async () => {
  request.mockReturnValue(new Promise(() => {}))
  vi.setSystemTime(new Date('2026-01-01T10:01:00Z'))
  await render(live('2026-01-01T10:00:00+00:00'))
  await act(async () => { await vi.advanceTimersByTimeAsync(500) })
  expect(document.querySelector('.theo-live-counter')?.textContent).toBe('1:00')
})

function report() {
  const result = {
    report: 'Review', sites_found: 0, tools_used: 0, total_tokens: 0, duration_ms: 0,
    edited_at: '2026-01-01T10:00:00+00:00',
  }
  return <TheoReportOverlay requestId="item" isOwner question="Petra" result={result}
    pipelineTrace={null} durationMs={0} sitesFound={0} toolsUsed={0} onClose={vi.fn()} />
}

it('renders an edited_at value from datetime.now(UTC).isoformat()', async () => {
  await render(report())
  expect(document.body.textContent).toContain('edited ')
  expect(document.body.textContent).not.toContain('Invalid Date')
})

it('surfaces a refused debug log download', async () => {
  request.mockResolvedValue(new Response(null, { status: 503 }))
  await render(report())
  await act(async () => document.querySelector<HTMLElement>('.theo-trace-toggle')!.click())
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/503|unavailable|failed/i)
})

it('keeps publication disabled when a hidden divider could not be approved', async () => {
  const blocks = [
    { block_id: 'text', kind: 'paragraph', content: 'Review', state: 'approved' },
    { block_id: 'divider', kind: 'hr', content: '---', state: 'pending' },
  ]
  request.mockResolvedValueOnce(Response.json({ version: 1, blocks })).mockResolvedValueOnce(new Response(null, { status: 409 }))
  await render(<TheoWordpadEditor requestId="item" mdComponents={{}} onDiscard={vi.fn()} />)
  expect(request).toHaveBeenCalledTimes(2)
  expect(document.querySelector<HTMLButtonElement>('.theo-approval-publish-btn')?.disabled).toBe(true)
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/409|approval|failed/i)
})

it('uses the active login when the editor cannot reach persistent storage', async () => {
  await render(null)
  vi.stubGlobal('localStorage', { getItem() { throw new Error('Storage unavailable') } })
  request.mockResolvedValueOnce(Response.json({ version: 1, blocks: [] }))
  await render(<TheoWordpadEditor requestId="item" mdComponents={{}} onDiscard={vi.fn()} />)
  expect(request).toHaveBeenCalledOnce()
  expect(document.querySelector('.theo-wordpad-frame')).not.toBeNull()
})

it('uses the active login for individual review decisions with storage blocked', async () => {
  const { default: WordpadBlock } = await vi.importActual<typeof import('../WordpadBlock')>('../WordpadBlock')
  await render(null)
  vi.stubGlobal('localStorage', { getItem() { throw new Error('Storage unavailable') } })
  const onResponse = vi.fn()
  request.mockResolvedValueOnce(Response.json({ version: 2, blocks: [] }))
  await render(<WordpadBlock requestId="item" block={{
    block_id: 'table', content_hash: 'test', content: '| Date |', kind: 'table',
    state: 'pending', position: { segment_idx: 0, block_idx: 0 },
  }} version={1} mdComponents={{}} onResponse={onResponse} onFocusEditor={vi.fn()} onImageClick={vi.fn()} lightboxStart={0} />)
  await act(async () => document.querySelector<HTMLElement>('.theo-wordpad-footer-btn.approve')!.click())
  expect(onResponse).toHaveBeenCalledOnce()
})
