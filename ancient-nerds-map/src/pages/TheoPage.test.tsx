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
vi.mock('../components/theo/TheoWordpadEditor', () => ({
  default: ({ onReportChange, onDiscard }: { onReportChange: (report: string) => void; onDiscard: () => void }) => (
    <button id="save-edit" onClick={() => { onReportChange('The corrected text.'); onDiscard() }} />
  ),
}))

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

/** The page loads the report view on demand. */
async function renderWithReports() {
  await import('../components/theo/TheoReportOverlay')
  await import('../components/theo/TheoWordpadEditor')
  await render()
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

it('promises a dossier at launch and names who writes the paper', async () => {
  await reachSources()
  await click('.theo-next-btn')
  await click('.theo-next-btn')
  const hint = document.querySelector('.theo-tutorial-body')?.textContent
  expect(hint).toContain('assemble a research dossier')
  expect(hint).toContain('Our team then turns the dossier into a paper')
  expect(hint).not.toContain('assemble a narrative paper')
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

function answerPaper(fields: Record<string, unknown>) {
  answer('GET theo/research', [{ id: 'item', status: 'completed', question, ...fields }])
  answer('GET research/item', {
    id: 'item', status: 'completed', question, pipeline_trace: null, slug: null, ...fields,
    result: { report: 'The first text.', edited_at: '2020-05-05T10:00:00+00:00' },
  })
}

/** What Copy link of the open report puts on the clipboard. */
async function sharedLink() {
  const writeText = vi.fn(async () => {})
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  await click('.theo-report-share')
  expect(writeText).toHaveBeenCalledOnce()
  return (writeText.mock.calls as unknown[][])[0][0]
}

it('shares the public page of an own published paper and offers no edit', async () => {
  answerPaper({ is_public: true, slug: 'petra-trade' })
  await renderWithReports()
  await click('.theo-btn-view')
  expect(document.querySelector('.theo-edit-btn')).toBeNull()
  expect(await sharedLink()).toBe(location.origin + '/research/petra-trade')
})

it('opens the reader when the paper was published after the list loaded', async () => {
  answerPaper({ is_public: true, slug: 'petra-trade' })
  answer('GET theo/research', [{ id: 'item', status: 'completed', question, is_public: false }])
  await renderWithReports()
  await click('.theo-btn-review')
  expect(document.querySelector('.theo-report-body')?.textContent).toBe('The first text.')
})

it('keeps an own unpublished paper editable and without a public address', async () => {
  answerPaper({ is_public: false })
  await renderWithReports()
  await click('.theo-btn-review')
  await click('#save-edit')
  expect(document.querySelector('.theo-edit-btn')).not.toBeNull()
  expect(await sharedLink()).not.toContain('/research/')
})

it('keeps an open edit while the login expires and the same account signs in again', async () => {
  answer('GET auth/me', { id: 'account', username: 'visitor' })
  answerPaper({ is_public: false })
  await renderWithReports()
  await click('.theo-btn-review')
  const editor = document.querySelector('#save-edit')
  expect(editor).not.toBeNull()
  for (const token of [null, 'renewed']) {
    await act(async () => storeAuthToken(token))
    // The same element: what is typed in it is still there.
    expect(document.querySelector('#save-edit')).toBe(editor)
    expect(document.querySelector('.theo-check-btn') !== null).toBe(token !== null)
  }
})

it('closes the open report of the previous account when another one signs in', async () => {
  answer('GET auth/me', { id: 'account', username: 'visitor' })
  answerPaper({ is_public: false })
  await renderWithReports()
  await click('.theo-btn-review')
  answer('GET auth/me', { id: 'other', username: 'other' })
  answer('GET theo/research', [])
  await act(async () => storeAuthToken('other'))
  expect(document.querySelector('#save-edit')).toBeNull()
  expect(document.querySelector('.theo-btn-review')).toBeNull()
})

it('shares the public page of a suggested duplicate', async () => {
  answer('POST theo/check-duplicates', { matches: [{ paper_slug: 'petra-trade', paper_title: 'Petra', score: 0.8 }] })
  answer('GET public/petra-trade', { slug: 'petra-trade', question, result: { report: 'Their text.' } })
  await renderWithReports()
  await click('.theo-check-btn')
  await click('.theo-inline-dup-read')
  expect(await sharedLink()).toBe(location.origin + '/research/petra-trade')
})

it('shows a saved edit without the date of the edit before it', async () => {
  answerPaper({ is_public: false, approved_by: 'visitor' })
  await renderWithReports()
  await click('.theo-btn-view')
  const dated = `edited ${new Date('2020-05-05T10:00:00Z').toLocaleDateString()}`
  expect(document.querySelector('.theo-report-meta-row')?.textContent).toContain(dated)
  await click('.theo-edit-btn')
  await click('#save-edit')
  expect(document.querySelector('.theo-report-body')?.textContent).toBe('The corrected text.')
  expect(document.querySelector('.theo-report-meta-row')?.textContent).not.toContain('edited')
})

it.each([
  ['too short', 'a'.repeat(199), '199 / 200 min.', false],
  ['long enough', 'a'.repeat(200), '200 characters \u2713', true],
  ['short without its spaces', 'a'.repeat(199) + '   ', '199 / 200 min.', false],
  ['the longest the API takes', '\u{12000}'.repeat(4000), '4000 characters \u2713', true],
  ['longer than the API takes', 'a'.repeat(4001), '4001 / 4000 max.', false],
])('counts a topic that is %s as the check and the API do', async (_, prompt, counter, accepted) => {
  sessionStorage.setItem('theo_question', prompt)
  await render()
  const shown = document.querySelector('.theo-input-counter')!
  expect(shown.textContent).toBe(counter)
  expect(shown.classList.contains('met')).toBe(accepted)
  expect(document.querySelector<HTMLButtonElement>('.theo-check-btn')!.disabled).toBe(!accepted)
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
