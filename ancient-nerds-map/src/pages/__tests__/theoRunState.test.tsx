/** @vitest-environment jsdom */
/** The page and the live view together: what a queued, running or published row lets the user see and do. */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../../contexts/AuthContext'
import { storeAuthToken } from '../../contexts/authToken'
import TheoPage from '../TheoPage'

vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/theo/LiveResearchPanel', () => ({ default: () => null }))
vi.mock('../../components/theo/TheoReportOverlay', () => ({
  default: ({ initialEditing }: { initialEditing?: boolean }) => <div id="report" data-editing={String(initialEditing)} />,
}))
vi.mock('../../components/NervLoadingBar', () => ({
  NervLoadingBar: ({ label, sublabel }: { label?: string; sublabel?: string }) => <span>{label} {sublabel}</span>,
}))

const NOW = Date.parse('2026-01-01T10:00:00Z')
const question = 'Trace the evidence for ancient trade routes at Petra. '.repeat(5)

let root: Root
const answers = new Map<string, unknown>()
const streams = new Map<string, ReadableStreamDefaultController<Uint8Array>>()
const submitted = vi.fn()

beforeEach(() => {
  vi.useFakeTimers({ now: NOW })
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', async (url: string, opts?: RequestInit) => {
    const [id, leaf] = new URL(url, location.href).pathname.split('/').slice(-2)
    if (leaf === 'stream') {
      return new Response(new ReadableStream<Uint8Array>({ start: controller => { streams.set(id, controller) } }))
    }
    const key = `${opts?.method ?? 'GET'} ${id}/${leaf}`
    if (key === 'POST theo/research') submitted(JSON.parse(String(opts?.body)))
    return answers.has(key) ? Response.json(answers.get(key)) : Response.json({ detail: key }, { status: 503 })
  })
  answers.set('GET auth/me', { username: 'visitor' })
  answers.set('GET theo/me', { username: 'visitor', has_researcher_role: true })
  answers.set('GET theo/public', { papers: [], total: 0 })
  answers.set('GET theo/research', [])
  answers.set('GET theo/adapters', {})
  answers.set('GET theo/specialists', {})
  answers.set('POST theo/check-relevance', { relevant: true, reason: '' })
  answers.set('POST theo/check-duplicates', { matches: [] })
  answers.set('POST theo/research', { id: 'first' })
  sessionStorage.setItem('theo_question', question)
  storeAuthToken('test')
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  sessionStorage.clear()
  storeAuthToken(null)
  answers.clear()
  streams.clear()
  submitted.mockClear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function render() {
  // The page loads both overlays on demand. Their modules are ready before the clock is faked forward.
  await import('../../components/theo/TheoResearchLive')
  await import('../../components/theo/TheoReportOverlay')
  await act(async () => root.render(<AuthProvider><TheoPage /></AuthProvider>))
}

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLElement>(selector)!.click())
}

/** Wait for the next list poll (every 10 s) and the live view's 500 ms clock after it. */
async function poll(items: Array<Record<string, unknown>>) {
  answers.set('GET theo/research', items.map(item => ({ question, is_public: false, approved_by: null, ...item })))
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
}

async function send(id: string, event: Record<string, unknown>) {
  await act(async () => {
    streams.get(id)!.enqueue(new TextEncoder().encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`))
    await vi.advanceTimersByTimeAsync(0)
  })
}

async function reachLaunch() {
  await render()
  await click('.theo-check-btn')
  await click('.theo-next-btn')
  await click('.theo-next-btn')
  await click('.theo-next-btn')
}

async function type(value: string) {
  const input = document.querySelector<HTMLTextAreaElement>('.theo-input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const elapsed = () => document.querySelector('.theo-live-counter')?.textContent
const at = (seconds: number) => new Date(NOW + seconds * 1000).toISOString()

it('offers a published paper without an approval for reading, not for an edit the server refuses', async () => {
  answers.set('GET theo/research', [{ id: 'paper', status: 'completed', question, is_public: true, approved_by: null }])
  answers.set('GET research/paper', { id: 'paper', question, result: { report: 'Text' } })
  await render()
  expect(document.querySelector('.theo-btn-review')).toBeNull()
  await click('.theo-btn-view')
  expect(document.querySelector<HTMLElement>('#report')?.dataset.editing).toBe('false')
})

it('opens the review again once the paper is withdrawn', async () => {
  answers.set('GET theo/research', [{ id: 'paper', status: 'completed', question, is_public: false, approved_by: null }])
  answers.set('GET research/paper', { id: 'paper', question, result: { report: 'Text' } })
  await render()
  expect(document.querySelectorAll('.theo-btn-view')).toHaveLength(1)
  await click('.theo-btn-review')
  expect(document.querySelector<HTMLElement>('#report')?.dataset.editing).toBe('true')
})

it('counts elapsed time from the start of the run, not from the submission', async () => {
  await reachLaunch()
  await click('.theo-submit-btn')
  await poll([{ id: 'first', status: 'queued', started_at: null }])
  expect(elapsed()).toBe('—')
  await poll([{ id: 'first', status: 'running', created_at: at(0), started_at: at(15) }])
  await act(async () => { await vi.advanceTimersByTimeAsync(5_000) })
  expect(elapsed()).toBe('0:10')
})

it('does not count on from an attempt that was put back into the queue', async () => {
  await render()
  await poll([{ id: 'first', status: 'running', started_at: at(0) }])
  await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
  expect(elapsed()).toBe('0:11')
  await poll([{ id: 'first', status: 'queued', started_at: at(0) }])
  await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
  expect(elapsed()).toBe('—')
})

it('reports no elapsed time for a run that ended before its start was known', async () => {
  await reachLaunch()
  await click('.theo-submit-btn')
  await send('first', { type: 'done', status: 'failed' })
  await poll([{ id: 'first', status: 'failed', started_at: at(2) }])
  expect(document.querySelector('.theo-live-progress')?.textContent).toContain('RESEARCH FAILED')
  expect(elapsed()).toBe('—')
})

it('starts the next run in a fresh live view after the open one has ended', async () => {
  await render()
  await poll([{ id: 'first', status: 'running', started_at: at(0) }])
  await send('first', { type: 'status', content: 'First run reading' })
  await send('first', { type: 'done', status: 'researched' })
  expect(document.querySelector('.theo-live-progress')?.textContent).toContain('COMPLETE')
  await poll([
    { id: 'second', status: 'running', started_at: at(15) },
    { id: 'first', status: 'researched', started_at: at(0) },
  ])
  expect(streams.has('second')).toBe(true)
  expect(document.querySelector('.theo-live-progress')?.textContent).toContain('CONNECTING')
  expect(document.querySelector('.theo-live-body')?.textContent).not.toContain('First run')
})

it('shows a deferred run as live again once it is retried', async () => {
  await render()
  await poll([{ id: 'first', status: 'running', started_at: at(0) }])
  await send('first', { type: 'done', status: 'deferred' })
  await poll([{ id: 'first', status: 'deferred', started_at: at(0) }])
  expect(document.querySelector('.theo-live-progress')?.textContent).toContain('HALTED RESEARCH DEFERRED')
  await poll([{ id: 'first', status: 'running', started_at: at(25) }])
  await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
  expect(document.querySelector('.theo-live-progress')?.textContent).toContain('CONNECTING')
  expect(elapsed()).toBe('0:06')
})

it('announces new directions with the count and angle the specialist event carries', async () => {
  // The event as pipeline/lyra/handlers/angle_specialist.py sends it.
  const found = (count: number) => ({
    type: 'pipeline', stage: 'specialist_a1', status: 'done',
    meta: { angle: 'Incense trade', new_claims: 3, raw_new_claims: 4, rabbit_holes: count, total_claims: 9, round: 2 },
  })
  const notice = () => document.querySelector('.theo-rabbit-flash')?.textContent ?? ''
  await render()
  await poll([{ id: 'first', status: 'running', started_at: at(0) }])
  await send('first', { type: 'pipeline', stage: 'decomposition', status: 'done', meta: { angles: 1, angle_topics: ['Incense trade'] } })
  await send('first', found(0))
  expect(notice()).toBe('')
  await send('first', found(2))
  expect(notice()).toContain('2 new directions from Incense trade')
  await act(async () => { await vi.advanceTimersByTimeAsync(4_000) })
  await send('first', found(1))
  // A later notice keeps its own five seconds.
  await act(async () => { await vi.advanceTimersByTimeAsync(4_000) })
  expect(notice()).toContain('1 new direction from Incense trade')
  await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
  expect(notice()).toBe('')
})

it.each([
  ['cleared', ''], ['shorter than the API accepts', '  Petra?  '], ['longer than the API accepts', 'a'.repeat(4001)],
])('blocks the launch and names the limits when the prompt was %s on the last step', async (_, prompt) => {
  await reachLaunch()
  const limits = /10 to 4,?000 characters/
  expect(document.querySelector('.theo-form')!.textContent).not.toMatch(limits)
  await type(prompt)
  expect(document.querySelector<HTMLButtonElement>('.theo-submit-btn')!.disabled).toBe(true)
  expect(document.querySelector('.theo-form [role=alert]')?.textContent).toMatch(limits)
  await type(question)
  await click('.theo-submit-btn')
  expect(submitted).toHaveBeenCalledWith({ question: question.trim() })
})

it('counts characters as the API does', async () => {
  await reachLaunch()
  // 4,000 code points, but 8,000 UTF-16 units.
  const prompt = '\u{12000}'.repeat(4000)
  await type(prompt)
  await click('.theo-submit-btn')
  expect(submitted).toHaveBeenCalledWith({ question: prompt })
})
