/**
 * A chat request belongs to the conversation it was asked in, which the reader can
 * leave or delete before the answer arrives. Also covers what the chat reads back
 * from storage and where the links inside an answer lead.
 *
 * @vitest-environment jsdom
 */

import { StrictMode, act, type ComponentProps } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import LyraChatModal from '../../LyraChatModal'
import { _resetAuthTokenForTests, AUTH_TOKEN_KEY } from '../../../contexts/authToken'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const STORAGE_KEY = 'lyra_conversations'
const FAILURE = 'The answer was lost'

let root: Root | null = null
/** One chat request each. The balance and heartbeat reads are answered separately. */
let chatRequest: ReturnType<typeof vi.fn<(url: string, init?: RequestInit) => Promise<Response>>>

const $ = <T extends Element = HTMLElement>(selector: string) => document.querySelector<T>(selector)
const messages = () => [...document.querySelectorAll('.lyra-chat-msg-text')].map(m => m.textContent)
const stored = () => JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]') as
  { id: string; title: string; messages: { role: string; content: string }[] }[]

async function renderChat(props: Partial<ComponentProps<typeof LyraChatModal>> = {}) {
  const container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  await act(async () => root!.render(<StrictMode><LyraChatModal isOpen onClose={() => {}} {...props} /></StrictMode>))
}

async function click(target: string | Element) {
  const element = typeof target === 'string' ? $(target)! : target
  await act(async () => element.dispatchEvent(new MouseEvent('click', { bubbles: true })))
}

async function send(message: string) {
  const field = $<HTMLTextAreaElement>('.lyra-chat-input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(field, message)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await click('.lyra-chat-send-btn')
}

async function openFromHistory(title: string) {
  await click('[title="Chat history"]')
  const item = [...document.querySelectorAll('.lyra-chat-history-item')].find(i => i.textContent!.includes(title))
  await click(item!)
}

/** What the n-th chat request carried. */
const sent = (n: number) => {
  const init = chatRequest.mock.calls[n][1]!
  return { body: JSON.parse(init.body as string), signal: init.signal! }
}

const frames = (...events: object[]) => events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('')
const answer = (content: string, ...before: object[]) =>
  new Response(frames(...before, { type: 'diffusion', content }, { type: 'done' }))

/** A request that stays open until the test lets it answer or fail. */
function pendingAnswer() {
  let push!: (text: string) => void
  let end!: () => void
  const body = new ReadableStream({
    start(controller) {
      push = text => controller.enqueue(new TextEncoder().encode(text))
      end = () => controller.close()
    },
  })
  chatRequest.mockResolvedValueOnce(new Response(body))
  return {
    say: (...events: object[]) => act(async () => push(frames(...events))),
    finish: (...events: object[]) => act(async () => { push(frames(...events)); end() }),
  }
}

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem(AUTH_TOKEN_KEY, 'login')
  Element.prototype.scrollIntoView = vi.fn()
  chatRequest = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>()
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) =>
    url.endsWith('/lyra/chat') ? chatRequest(url, init) : new Response(JSON.stringify({ credits: 5 }))))
})

afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  _resetAuthTokenForTests()
})

describe('leaving a chat before its answer arrives', () => {
  it('reports a late failure in the chat that asked, not in the new one', async () => {
    await renderChat()
    const request = pendingAnswer()
    await send('Where is Petra?')
    await click('[title="New chat"]')
    await request.finish({ type: 'error', error: FAILURE })

    expect($('.lyra-chat-error')).toBeNull()
    expect(messages()).toEqual([])

    await openFromHistory('Where is Petra?')
    expect($('.lyra-chat-error')?.textContent).toContain(FAILURE)
    chatRequest.mockResolvedValueOnce(answer('In Jordan.'))
    await click('.lyra-chat-retry-btn')
    expect(sent(1).body.message).toBe('Where is Petra?')
    expect(messages().at(-1)).toBe('In Jordan.')
  })

  it('saves a late answer to the chat that asked and leaves the open chat alone', async () => {
    const onHighlightSites = vi.fn()
    await renderChat({ onHighlightSites })
    chatRequest.mockResolvedValueOnce(answer('A Roman town.'))
    await send('What is Pompeii?')
    await click('[title="New chat"]')
    const request = pendingAnswer()
    await send('Where is Petra?')
    await openFromHistory('What is Pompeii?')
    await request.finish(
      { type: 'sites', sites: [{ id: 'petra', name: 'Petra', lat: 30, lon: 35 }] },
      { type: 'diffusion', content: 'In Jordan.' },
      { type: 'done' },
    )

    expect(messages()).toEqual(['What is Pompeii?', 'A Roman town.'])
    expect(onHighlightSites).not.toHaveBeenCalled()
    const contents = Object.fromEntries(stored().map(c => [c.title, c.messages.map(m => m.content)]))
    expect(contents).toEqual({
      'Where is Petra?': ['Where is Petra?', 'In Jordan.'],
      'What is Pompeii?': ['What is Pompeii?', 'A Roman town.'],
    })
  })

  it('shows the running answer again when the reader comes back to it', async () => {
    await renderChat()
    const request = pendingAnswer()
    await send('Where is Petra?')
    await click('[title="New chat"]')
    await request.say({ type: 'diffusion', content: 'In Jor' })
    await openFromHistory('Where is Petra?')
    expect(messages()).toEqual(['Where is Petra?', 'In Jor'])
    await request.finish({ type: 'diffusion', content: 'In Jordan.' }, { type: 'done' })
    expect(messages()).toEqual(['Where is Petra?', 'In Jordan.'])
  })

  it('ends the request of a deleted chat without a trace', async () => {
    await renderChat()
    const request = pendingAnswer()
    await send('Where is Petra?')
    await click('[title="New chat"]')
    await click('[title="Chat history"]')
    await click('.lyra-chat-history-item-delete')

    expect(sent(0).signal.aborted).toBe(true)
    expect($('.lyra-chat-stop-btn')).toBeNull()
    await request.finish({ type: 'diffusion', content: 'In Jordan.' }, { type: 'done' })
    expect(stored()).toEqual([])
    expect(messages()).toEqual([])
    expect($('.lyra-chat-error')).toBeNull()
  })

  it('shows the trace of the open chat, live only while that chat is answered', async () => {
    await renderChat()
    const trace = (duration_ms: number) => ({ type: 'pipeline', stage: 'llm_round', status: 'done', duration_ms, meta: null })
    const done = { type: 'done', metadata: { tokens: { input: 1, output: 1 } } }
    chatRequest.mockResolvedValueOnce(new Response(frames(trace(1000), { type: 'diffusion', content: 'A town.' }, done)))
    await send('What is Pompeii?')
    await click('.lp-msg-badge')
    await click('[title="New chat"]')
    const request = pendingAnswer()
    await send('Where is Petra?')
    await request.say(trace(2000))
    expect($('.lp-summary-row')?.textContent).toContain('2.0s')
    expect($('.lp-live-badge')).not.toBeNull()

    await click('.lp-hdr-btn[title="Close"]')
    await openFromHistory('What is Pompeii?')
    await click('.lp-msg-badge')
    await openFromHistory('Where is Petra?')
    expect($('.lp-summary-row')?.textContent).toContain('2.0s')
    await openFromHistory('What is Pompeii?')
    expect($('.lp-summary-row')?.textContent).toContain('1.0s')
    expect($('.lp-live-badge')).toBeNull()
    await request.finish(done)
  })

  it('drops the refusal of an overlong draft when the reader leaves the chat', async () => {
    await renderChat()
    chatRequest.mockResolvedValueOnce(answer('In Jordan.'))
    await send('Where is Petra?')
    await send('x'.repeat(4001))
    expect($('.lyra-chat-error')?.textContent).toContain('4000')
    await click('[title="New chat"]')
    await openFromHistory('Where is Petra?')
    expect($('.lyra-chat-error')).toBeNull()
  })

  it('does not send an interrupted answer without text back as history', async () => {
    await renderChat()
    chatRequest.mockResolvedValueOnce(new Response(frames({ type: 'status', content: 'Searching...' })))
    await send('Where is Petra?')
    expect($('.lyra-chat-error')?.textContent).toContain('interrupted')
    chatRequest.mockResolvedValueOnce(answer('In Jordan.'))
    await send('Once more')
    // The model's API refuses an empty turn, so every later question failed too.
    expect(sent(1).body.history).toEqual([
      { role: 'user', content: 'Where is Petra?' },
    ])
  })

  it('offers no retry of an older question when the credits are used up', async () => {
    await renderChat()
    chatRequest.mockResolvedValueOnce(new Response(frames(
      { type: 'diffusion', content: 'In Jordan.' }, { type: 'done', metadata: { credits_remaining: 0 } })))
    await send('Where is Petra?')
    await send('What is Pompeii?')
    expect($('.lyra-chat-error')?.textContent).toContain('No credits remaining')
    expect($('.lyra-chat-retry-btn')).toBeNull()
  })
})

describe('stored chat history', () => {
  const message = { id: 'a', role: 'user', content: 'Hi', timestamp: '2026-12-01T10:00:00.000Z' }
  const chat = { id: 'chat', title: 'Hi', updatedAt: 1764583200000, messages: [message] }

  it('lists a valid conversation', async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify([chat]))
    await renderChat()
    await openFromHistory('Hi')
    expect(messages()).toEqual(['Hi'])
  })

  it.each([
    ['no date', { ...chat, updatedAt: undefined }],
    ['a date out of range', { ...chat, updatedAt: 1e20 }],
    ['a message without a date', { ...chat, messages: [{ ...message, timestamp: undefined }] }],
    ['a message with an unreadable date', { ...chat, messages: [{ ...message, timestamp: 'yesterday' }] }],
    ['an unknown role', { ...chat, messages: [{ ...message, role: 'system' }] }],
    ['a message without text', { ...chat, messages: [{ ...message, content: undefined }] }],
    ['an empty message entry', { ...chat, messages: [null] }],
  ])('reports history with %s as unavailable and keeps it', async (_case, conversation) => {
    const raw = JSON.stringify([conversation])
    localStorage.setItem(STORAGE_KEY, raw)
    await renderChat()
    await click('[title="Chat history"]')
    expect($('.lyra-chat-history-list')?.textContent).toBe('Chat history unavailable.')
    chatRequest.mockResolvedValueOnce(answer('In Jordan.'))
    await send('Where is Petra?')
    await click('[title="New chat"]')
    expect(localStorage.getItem(STORAGE_KEY)).toBe(raw)
  })
})

it('counts the parallel retrieval phase once in both totals', async () => {
  const stage = (name: string, duration_ms: number, status = 'done') =>
    ({ type: 'pipeline', stage: name, status, duration_ms, meta: null })
  await renderChat()
  chatRequest.mockResolvedValueOnce(new Response(frames(
    stage('auto_retrieve', 4000), stage('filter_extraction', 4000), stage('news_augmentation', 500),
    stage('tool_call', 700), stage('llm_round', 1000),
    { type: 'diffusion', content: 'In Jordan.' },
    { type: 'done', metadata: { tokens: { input: 1, output: 1 } } },
  )))
  await send('Where is Petra?')
  expect($('.lp-msg-badge')?.textContent).toBe('5.5s')
  expect($('.lp-summary-row')?.textContent).toContain('Total: 5.5s')
})

it('names no total while no stage has taken any time', async () => {
  await renderChat()
  const request = pendingAnswer()
  await send('Where is Petra?')
  await request.say({ type: 'pipeline', stage: 'pipeline_init', status: 'done', duration_ms: 0, meta: {} })
  expect($('.lp-model-bar')).not.toBeNull()
  expect($('.lp-summary')).toBeNull()
  await request.finish({ type: 'done' })
})

describe('links inside an answer', () => {
  it.each([
    ['it_roman_principate', 'roman'],
    ['it_roman_dominate', 'roman'],
    ['eg_old_kingdom', 'egyptian'],
  ])('opens the globe empire behind the Seshat polity %s', async (polity, empire) => {
    const onOpenEmpirePopup = vi.fn()
    const onClose = vi.fn()
    await renderChat({ onOpenEmpirePopup, onClose })
    chatRequest.mockResolvedValueOnce(answer(`The [empire](empire:${polity}) grew.`))
    await send('Who ruled?')
    await click('.lyra-empire-chip')
    expect(onOpenEmpirePopup).toHaveBeenCalledExactlyOnceWith(empire, polity)
    // The popup opens on the globe, which the chat covers, as with a site.
    expect(onClose).toHaveBeenCalledOnce()
  })

  it('names an empire without a globe counterpart as plain text', async () => {
    await renderChat({ onOpenEmpirePopup: vi.fn() })
    chatRequest.mockResolvedValueOnce(answer('The [Mongol Empire](empire:mn_mongol_empire) grew.'))
    await send('Who ruled?')
    expect(messages().at(-1)).toBe('The Mongol Empire grew.')
    expect($('.lyra-empire-chip')).toBeNull()
  })

  it('names an empire as plain text where no globe can open it', async () => {
    await renderChat()
    chatRequest.mockResolvedValueOnce(answer('The [Roman Empire](empire:it_roman_principate) grew.'))
    await send('Who ruled?')
    expect(messages().at(-1)).toBe('The Roman Empire grew.')
    expect($('.lyra-empire-chip')).toBeNull()
  })

  it('plays a video from the cited moment, not from another story of the same video', async () => {
    const story = { video_id: 'study123456', channel: 'History' }
    await renderChat()
    chatRequest.mockResolvedValueOnce(answer(
      '[First](lyra-video:study123456:90) and [second](lyra-video:study123456:0)',
      { type: 'news', news: [
        { ...story, headline: 'Late find', timestamp_seconds: 600 },
        { ...story, headline: 'Cited find', timestamp_seconds: 90 },
      ] },
    ))
    await send('Which finds?')
    const [first, second] = document.querySelectorAll<HTMLButtonElement>('.lyra-inline-video')
    expect(first.title).toBe('Cited find')
    await click(first)
    expect($<HTMLAnchorElement>('.lyra-inline-video-external')!.href).toMatch(/&t=90$/)
    await click('.lyra-inline-video-thumb')
    expect($<HTMLIFrameElement>('.lyra-inline-video-iframe-wrap iframe')!.src).toContain('start=90&')
    await click(second)
    expect([...document.querySelectorAll<HTMLAnchorElement>('.lyra-inline-video-external')].at(-1)!.href)
      .toMatch(/&t=0$/)
  })

  it('does not take the news of an answer for another chat into the open one', async () => {
    await renderChat()
    chatRequest.mockResolvedValueOnce(answer('[Clip](lyra-video:study123456:90)'))
    await send('Which finds?')
    await click('[title="New chat"]')
    const request = pendingAnswer()
    await send('Where is Petra?')
    await openFromHistory('Which finds?')
    await request.finish({ type: 'news', news: [
      { video_id: 'study123456', channel: 'History', headline: 'Unrelated', timestamp_seconds: 90 },
    ] }, { type: 'done' })
    await click('[title="Search sites"]') // Any redraw of the open chat.
    expect($('.lyra-inline-video')!.title).toBe('Watch on YouTube')
  })
})

describe('the copy buttons of an answer', () => {
  const writeText = vi.fn<(text: string) => Promise<void>>()
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

  beforeEach(async () => {
    writeText.mockReset().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    vi.stubGlobal('alert', vi.fn())
    await renderChat()
    chatRequest.mockResolvedValueOnce(answer('It lies at [30.3, 35.4](lyra-coord:30.3,35.4).'))
    await send('Where is Petra?')
    vi.useFakeTimers()
  })
  afterEach(() => { vi.useRealTimers() })

  it.each([
    ['.lyra-chat-copy-btn', 'It lies at [30.3, 35.4](lyra-coord:30.3,35.4).'],
    ['.lyra-inline-coord-copy', '30.3, 35.4'],
  ])('%s confirms its newest copy alone', async (button, text) => {
    const copied = () => $(button)!.classList.contains('copied')
    await click(button)
    expect(writeText).toHaveBeenCalledExactlyOnceWith(text)
    expect(copied()).toBe(true)
    await wait(1500)
    await click(button)
    // The timer of the first copy ends in here.
    await wait(1999)
    expect(copied()).toBe(true)
    await wait(1)
    expect(copied()).toBe(false)

    await click(button)
    writeText.mockRejectedValueOnce(new Error('Clipboard denied'))
    await click(button)
    expect(copied()).toBe(false)
  })
})
