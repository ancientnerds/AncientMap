/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../contexts/AuthContext'
import { storeAuthToken } from '../contexts/authToken'
import TheoPage from './TheoPage'

vi.mock('../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../components/theo/LiveResearchPanel', () => ({ default: () => null }))
vi.mock('../components/theo/TheoResearchLive', () => ({ default: () => null }))

let root: Root
const question = 'Trace the evidence for ancient trade routes at Petra. '.repeat(5)
const requests = new Map<string, () => Promise<Response>>()
const submitted = vi.fn()

function answer(route: string, value: unknown, status = 200) {
  requests.set(route, async () => Response.json(value, { status }))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('confirm', () => true)
  vi.stubGlobal('fetch', async (url: string, opts?: RequestInit) => {
    const path = new URL(url, location.href).pathname.split('/').slice(-2).join('/')
    const key = (opts?.method ?? 'GET') + ' ' + path
    if (key === 'POST theo/research') submitted(JSON.parse(String(opts?.body)))
    return requests.get(key)?.() ?? Response.json({ detail: key + ' unavailable' }, { status: 503 })
  })
  answer('GET auth/me', { username: 'visitor' })
  answer('GET theo/me', { username: 'visitor', has_researcher_role: true })
  answer('GET theo/public', { papers: [], total: 0 })
  answer('GET theo/research', [])
  answer('POST theo/check-relevance', { relevant: true, reason: '' })
  answer('POST theo/check-duplicates', { matches: [] })
  answer('GET theo/adapters', {})
  answer('GET theo/specialists', {})
  sessionStorage.setItem('theo_question', question)
  storeAuthToken('test')
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  sessionStorage.clear()
  storeAuthToken(null)
  requests.clear()
  submitted.mockClear()
  vi.unstubAllGlobals()
})

async function render() {
  await act(async () => root.render(<AuthProvider><TheoPage /></AuthProvider>))
}

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLElement>(selector)!.click())
}

async function reachSources() {
  await render()
  await click('.theo-check-btn')
  await click('.theo-next-btn')
}

async function launch() {
  await click('.theo-next-btn')
  await click('.theo-next-btn')
  await click('.theo-submit-btn')
}

it('opens the wizard after same-tab token promotion and hides private results on logout', async () => {
  storeAuthToken(null)
  await render()
  expect(document.querySelector('.theo-login-prompt')).not.toBeNull()
  await act(async () => storeAuthToken('promoted'))
  expect(document.querySelector('.theo-check-btn')).not.toBeNull()
  await act(async () => storeAuthToken(null))
  expect(document.querySelector('.theo-check-btn')).toBeNull()
})

it('does not ask for a new Discord login on a temporary Theo profile failure', async () => {
  requests.delete('GET theo/me')
  await render()
  expect(document.querySelector('.theo-login-prompt')).toBeNull()
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/unavailable|503/i)
})

it('keeps research readable and flags blocked draft storage', async () => {
  vi.stubGlobal('sessionStorage', {
    getItem() { throw new Error('Storage unavailable') },
    clear() {},
  })
  await render()
  expect(document.querySelector('.theo-check-btn')).not.toBeNull()
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/draft/i)
})

it('keeps a confirmed research submission separate from draft cleanup failures', async () => {
  answer('POST theo/research', { id: 'item' })
  await reachSources()
  vi.stubGlobal('sessionStorage', { removeItem() { throw new Error('Storage unavailable') }, clear() {} })
  await launch()
  expect(document.querySelector('.theo-toast-error')).toBeNull()
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/draft/i)
})

it('submits web sources added without any other settings changes', async () => {
  await reachSources()
  const url = 'https://example.org/paper'
  const paste = new Event('paste', { bubbles: true })
  Object.defineProperty(paste, 'clipboardData', { value: { getData: () => url } })
  await act(async () => { document.querySelector('textarea[placeholder^="Paste article"]')!.dispatchEvent(paste) })
  expect(document.querySelector('.theo-video-chip')?.getAttribute('title')).toBe(url)
  await launch()
  expect(submitted).toHaveBeenCalledWith({ question: question.trim(), web_urls: [url] })
})

it('keeps the draft and reports an unconfirmed submission if no request id arrives', async () => {
  answer('POST theo/research', {})
  await reachSources()
  await launch()
  expect(sessionStorage.getItem('theo_question')).toBe(question)
  expect(document.querySelector('.theo-toast-error')?.textContent).toMatch(/confirm/i)
})

it('does not accept an edited question based on a previous check', async () => {
  let finish!: (response: Response) => void
  requests.set('POST theo/check-relevance', () => new Promise(resolve => { finish = resolve }))
  await render()
  await click('.theo-check-btn')
  const input = document.querySelector<HTMLTextAreaElement>('.theo-input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(input, 'Edited ' + question)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => finish(Response.json({ relevant: true, reason: '' })))
  expect(document.querySelector('.theo-next-btn')).toBeNull()
  expect(document.querySelector<HTMLButtonElement>('.theo-check-btn')!.disabled).toBe(false)
})

it('distinguishes unavailable duplicate search from no matches without making it mandatory', async () => {
  requests.delete('POST theo/check-duplicates')
  await render()
  await click('.theo-check-btn')
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/duplicate|similar/i)
  expect(document.querySelector<HTMLButtonElement>('.theo-next-btn')!.disabled).toBe(false)
})

it('reports when a suggested public paper can no longer be opened', async () => {
  answer('POST theo/check-duplicates', { matches: [{ paper_slug: 'missing', paper_title: 'Gone', score: 0.8 }] })
  await render()
  await click('.theo-check-btn')
  await click('.theo-inline-dup-read')
  expect(document.querySelector('.theo-toast-error')?.textContent).toMatch(/unavailable|503/i)
})

it('does not restore a deleted item when a previous poll finishes late', async () => {
  vi.useFakeTimers()
  try {
    const items = [{ id: 'item', status: 'completed', question }]
    answer('GET theo/research', items)
    answer('DELETE research/item', {})
    await render()
    let finish!: (response: Response) => void
    requests.set('GET theo/research', () => new Promise(resolve => { finish = resolve }))
    await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
    answer('GET theo/research', [])
    await click('.theo-btn-delete')
    expect(document.querySelector('.theo-btn-delete')).toBeNull()
    await act(async () => finish(Response.json(items)))
    expect(document.querySelector('.theo-btn-delete')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it('does not report a copied link before the clipboard confirms', async () => {
  const writeText = vi.fn(() => new Promise<void>(() => {}))
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  answer('GET theo/public', { papers: [{ slug: 'petra', title: 'Petra', published_at: '2026-01-01' }], total: 1 })
  await render()
  await click('.theo-public-card-share')
  expect(writeText).toHaveBeenCalledOnce()
  expect(document.querySelector('.theo-toast-ok')).toBeNull()
})

it.each(['adapters', 'specialists'])('marks unavailable %s instead of silently omitting the choices', async resource => {
  requests.delete('GET theo/' + resource)
  await reachSources()
  if (resource === 'specialists') await click('.theo-next-btn')
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/unavailable|503/i)
})

it.each(['public', 'research'])('keeps failed %s lists distinct from confirmed empty lists', async route => {
  requests.delete('GET theo/' + route)
  await render()
  const empty = route === 'public' ? 'No published research yet' : 'No research results yet'
  expect(document.body.textContent).not.toContain(empty)
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/unavailable|503/i)
})

it.each([
  ['queued', 'cancel'], ['completed', 'delete'], ['completed', 'unpublish'],
  ['completed', 'view'], ['failed', 'retry'],
])('shows server refusal for %s research on %s', async (status, action) => {
  answer('GET theo/research', [{ id: 'item', status, question, is_public: action === 'unpublish' }])
  await render()
  await click('.theo-btn-' + action)
  expect(document.querySelector('.theo-toast-error')?.textContent).toMatch(/unavailable|503/i)
})
