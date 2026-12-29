// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import PageHeader from '../layout/PageHeader'
import PipelineHexGraph from './PipelineHexGraph'
import StepDetailPanel from './StepDetailPanel'

vi.mock('../layout/HamburgerNav', () => ({ default: () => null }))

const request = vi.fn<typeof fetch>()
const online = () => Response.json({
  pipeline: 'news', status: 'online', last_heartbeat: null, last_cycle_ok: true,
  steps: { fetch: { status: 'run', elapsed: 3, count: 8 } },
})
let host: HTMLDivElement
let root: Root
const text = (selector: string) => host.querySelector(selector)?.textContent
const click = (selector: string) => host.querySelector<HTMLElement>(selector)!.click()

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('fetch', request)
  host = document.createElement('div')
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  document.head.replaceChildren()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  request.mockReset()
  sessionStorage.clear()
})

it('distinguishes a failed poll from a reported offline pipeline in the page header', async () => {
  request.mockResolvedValueOnce(online())
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ pipeline: 'news', status: 'offline', steps: {} }))
  await act(async () => root.render(<PageHeader>Stories</PageHeader>))
  expect(text('.page-header-live-text')).toBe('LIVE')
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
  expect(text('.page-header-live-text')).toBe('UNKNOWN')
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
  expect(text('.page-header-live-text')).toBe('OFFLINE')
})

it('ignores a previous tab response that arrives after the new status query failed', async () => {
  let release!: (response: Response) => void
  request.mockReturnValueOnce(new Promise<Response>(resolve => { release = resolve }))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
  await act(async () => root.render(<PipelineHexGraph pipeline="news" />))
  await act(async () => root.render(<PipelineHexGraph pipeline="radar" />))
  await act(async () => release(online()))
  expect(text('.phg-error')).toBe('HTTP 503')
  expect(text('.phg-status')).toBe('UNKNOWN')
  expect(host.querySelector('.phg-replay-btn')).toBeNull()
})

it('reports an active step as running in the detail view', async () => {
  request.mockResolvedValueOnce(online())
  await act(async () => root.render(<PipelineHexGraph pipeline="news" />))
  act(() => click('.hx.run'))
  expect(text('.sdp-badge')).toBe('RUN')
})

it.each(['run', 'done', 'fail', 'skip'] as const)('gives the detail badge of a step with status %s a filled background', status => {
  const style = document.head.appendChild(document.createElement('style'))
  style.textContent = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'StepDetailPanel.css'), 'utf8')
  document.body.appendChild(host)
  act(() => root.render(
    <StepDetailPanel stepId="fetch" label="Fetch" icon="F" stepData={{ status, elapsed: 3, count: 8 }} onClose={vi.fn()} />,
  ))
  const badge = getComputedStyle(host.querySelector('.sdp-badge')!)
  expect(badge.background).toMatch(/^var\(--nerv-/)
})

it('sends the logs credential only through the API header and clears logs on a step change', async () => {
  request.mockResolvedValueOnce(online()).mockResolvedValueOnce(new Response('Fetch-only result'))
  sessionStorage.setItem('lyra_admin_key', 'test')
  await act(async () => root.render(<PipelineHexGraph pipeline="news" />))
  act(() => click('.hx.run'))
  await act(async () => click('.sdp-logs-btn'))
  const [url, init] = request.mock.calls[1]
  expect.soft(new URL(String(url), 'https://example.org').searchParams.has('key')).toBe(false)
  expect.soft(new Headers(init?.headers).get('X-Admin-Key')).toBe('test')
  expect(text('.sdp-log-output')).toBe('Fetch-only result')
  act(() => click('.hx.idle'))
  expect(text('.sdp-label')).toBe('Retry')
  expect(host.querySelector('.sdp-log-output')).toBeNull()
})
