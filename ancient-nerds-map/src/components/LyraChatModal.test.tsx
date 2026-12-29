/**
 * The sign-in gate of the Lyra chat and the token store: the gate has to open
 * when the post-OAuth cookie is promoted in this tab (the /lyra.html login bug)
 * and when another tab signs in. Both listeners live in LyraChatModal and
 * nothing else imports the component — this test is what keeps them there.
 *
 * @vitest-environment jsdom
 */

import { StrictMode, act, type ComponentProps } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import LyraChatModal from './LyraChatModal'
import { _resetAuthTokenForTests, AUTH_TOKEN_KEY as KEY, storeAuthToken } from '../contexts/authToken'

// React only flushes effects inside act() when this flag is set.
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let fetchMock: ReturnType<typeof vi.fn>

function gate(): Element | null {
  return document.body.querySelector('.lyra-auth-gate')
}

function chatBody(): Element | null {
  return document.body.querySelector('.lyra-chat-body')
}

/** A real Response, so the code under test sees status, ok and json(). */
function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status })
}

async function renderModal(props: Partial<ComponentProps<typeof LyraChatModal>> = {}): Promise<void> {
  const container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => {
    root!.render(
      <StrictMode>
        <LyraChatModal isOpen onClose={() => {}} {...props} />
      </StrictMode>,
    )
  })
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  // jsdom has no layout, so the auto-scroll of the message list has no
  // implementation to call.
  Element.prototype.scrollIntoView = vi.fn()
  fetchMock = vi.fn().mockImplementation(async () => response({ credits: 5, is_unlimited: false }))
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(async () => {
  if (root) {
    await act(async () => {
      root!.unmount()
    })
  }
  root = null
  document.body.innerHTML = ''
  vi.useRealTimers()
  vi.unstubAllGlobals()
  _resetAuthTokenForTests()
})

describe('LyraChatModal sign-in gate', () => {
  it('shows the gate while no token is stored', async () => {
    await renderModal()

    expect(gate()).not.toBeNull()
    expect(chatBody()).toBeNull()
  })

  it('still opens when the browser blocks storage', async () => {
    vi.stubGlobal('localStorage', { getItem() { throw new Error('Storage unavailable') } })
    await renderModal()
    expect(gate()).not.toBeNull()
  })

  it('keeps the newer balance from a completed answer over an earlier profile read', async () => {
    localStorage.setItem(KEY, 'initial')
    let finish!: (r: Response) => void
    const pending = new Promise<Response>(resolve => { finish = resolve })
    fetchMock.mockImplementation(() => pending)
    await renderModal()
    fetchMock.mockResolvedValueOnce(new Response('data: {"type":"done","metadata":{"credits_remaining":3}}\n\n'))
    await send('First question')
    await act(async () => finish(response({ credits: 5 })))
    expect(document.querySelector('.lyra-credits-badge')?.textContent).toBe('3 credits')
  })

  it('opens when the OAuth cookie is promoted in this tab', async () => {
    await renderModal()
    expect(gate()).not.toBeNull()

    // AuthProvider's mount effect, announcing the promoted token.
    await act(async () => {
      storeAuthToken('jwt-from-oauth-cookie')
    })

    expect(gate()).toBeNull()
    expect(chatBody()).not.toBeNull()
  })

  it('opens when another tab signs in (storage event)', async () => {
    await renderModal()
    expect(gate()).not.toBeNull()

    localStorage.setItem(KEY, 'jwt-from-other-tab')
    await act(async () => {
      window.dispatchEvent(new StorageEvent('storage', { key: KEY }))
    })

    expect(gate()).toBeNull()
    expect(chatBody()).not.toBeNull()
  })

  it('keeps the token when the credits request answers 503', async () => {
    localStorage.setItem(KEY, 'jwt')
    fetchMock.mockResolvedValue(response({ detail: 'Service Unavailable' }, 503))

    await renderModal()
    await act(async () => {
      await Promise.resolve()
    })

    expect(localStorage.getItem(KEY)).toBe('jwt')
    expect(gate()).toBeNull()
  })

  it('drops the token when the credits request answers 401', async () => {
    localStorage.setItem(KEY, 'jwt-dead')
    fetchMock.mockResolvedValue(response({ detail: 'Unauthorized' }, 401))

    await renderModal()

    await vi.waitFor(() => expect(localStorage.getItem(KEY)).toBeNull())
    expect(gate()).not.toBeNull()
  })

  it.each([401, 403, 200])('ignores a late credits response (%i) from a previous login', async status => {
    localStorage.setItem(KEY, 'previous')
    let finish!: (r: Response) => void
    const pending = new Promise<Response>(resolve => { finish = resolve })
    fetchMock.mockImplementation(() => pending)
    await renderModal()
    fetchMock.mockResolvedValue(response({ credits: 9 }))
    await act(async () => storeAuthToken('current'))
    await act(async () => finish(response({ credits: 0 }, status)))

    expect(localStorage.getItem(KEY)).toBe('current')
    expect(document.querySelector('.lyra-credits-badge')?.textContent).toBe('9 credits')
  })
})

async function typeText(selector: string, value: string) {
  const field = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(selector)!
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLButtonElement>(selector)!.click())
}

async function send(message: string) {
  await typeText('.lyra-chat-input', message)
  await click('.lyra-chat-send-btn')
}

function answer(content: string) {
  const events = [{ type: 'diffusion', content }, { type: 'done' }]
  return new Response(events.map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''))
}

describe('Lyra chat requests', () => {
  beforeEach(async () => {
    localStorage.setItem(KEY, 'initial')
    await renderModal()
    fetchMock.mockClear()
  })

  it('does not sign out a new login when an old chat is refused', async () => {
    let finish!: (r: Response) => void
    fetchMock.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
    await send('First question')
    await act(async () => storeAuthToken('current'))
    await act(async () => finish(response({}, 403)))
    expect(localStorage.getItem(KEY)).toBe('current')
    expect(chatBody()).not.toBeNull()
    expect(document.querySelector('.lyra-chat-error')).toBeNull()
  })

  it('keeps an overlong question editable and out of the next request', async () => {
    const text = 'x'.repeat(4001)
    await send(text)
    expect(fetchMock).not.toHaveBeenCalled()
    expect(document.querySelector<HTMLTextAreaElement>('.lyra-chat-input')!.value).toBe(text)
    expect(document.querySelector('[role=alert]')?.textContent).toContain('4000')
    fetchMock.mockResolvedValueOnce(answer('OK'))
    await send('Corrected question')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).history).toEqual([])
  })

  it('bounds history by Unicode code points without shortening the displayed reply', async () => {
    const limit = 'x'.repeat(3999) + '🏛'
    const reply = limit + ' more detail'
    fetchMock.mockResolvedValueOnce(answer(reply)).mockResolvedValueOnce(answer('OK'))
    await send(limit)
    await send('Please explain')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body).history).toEqual([
      { role: 'user', content: limit },
      { role: 'assistant', content: limit },
    ])
    expect(document.body.textContent).toContain(reply)
  })

  it('does not overwrite a saved conversation with a new chat when a late answer arrives', async () => {
    let finish!: (r: Response) => void
    fetchMock.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
    await send('Keep this question')
    await click('[title="New chat"]')
    await act(async () => finish(answer('Late answer')))
    expect(JSON.parse(localStorage.getItem('lyra_conversations')!)[0].messages[0]?.content).toBe('Keep this question')
  })

  it('reports an invalid stream frame even if the server later sends done', async () => {
    fetchMock.mockResolvedValueOnce(new Response('data: {\n\ndata: {"type":"done"}\n\n'))
    await send('What happened?')
    expect(document.querySelector('.lyra-chat-error')).not.toBeNull()
    expect(localStorage.getItem('lyra_conversations')).toBeNull()
  })

  it('preserves unreadable chat history and warns the reader', async () => {
    localStorage.setItem('lyra_conversations', '{')
    fetchMock.mockResolvedValueOnce(answer('OK'))
    await send('History must be preserved')
    expect(localStorage.getItem('lyra_conversations')).toBe('{')
    expect(document.querySelector('[role=alert]')?.textContent).toMatch(/history|saved/i)
  })

  it('shows copy success only after the clipboard accepts the message', async () => {
    const writeText = vi.fn(() => new Promise<void>(() => {}))
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    fetchMock.mockResolvedValueOnce(answer('My answer'))
    await send('What happened?')
    await click('.lyra-chat-copy-btn')
    expect(writeText).toHaveBeenCalledWith('My answer')
    expect(document.querySelector('.lyra-chat-copy-btn.copied')).toBeNull()
  })

  it.each([503, 200])('distinguishes a failed search (%i) from an empty result', async status => {
    vi.useFakeTimers()
    fetchMock.mockResolvedValueOnce(response({}, status)).mockResolvedValueOnce(response({ sites: [] }))
    await click('[title="Search sites"]')
    await typeText('.lyra-chat-search-input', 'Petra')
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(document.querySelector('.lyra-chat-search-panel [role=alert]')).not.toBeNull()
    expect(document.body.textContent).not.toContain('No sites found')
    await typeText('.lyra-chat-search-input', 'Petraa')
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(document.body.textContent).toContain('No sites found')
  })

  it('cancels the previous search when the input is cleared', async () => {
    vi.useFakeTimers()
    let finish!: (r: Response) => void
    fetchMock.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
    await click('[title="Search sites"]')
    await typeText('.lyra-chat-search-input', 'Petra')
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    await typeText('.lyra-chat-search-input', '')
    await act(async () => finish(response({ sites: [{ id: 'a', n: 'Stale site', s: 'db', lo: 1, la: 2 }] })))
    expect(document.querySelector('.lyra-chat-search-results')?.textContent).toBe('')
  })

  it('surfaces a failed detail request from the search selection', async () => {
    vi.useFakeTimers()
    fetchMock.mockResolvedValueOnce(response({ sites: [{ id: 'a', n: 'Petra', s: 'db', lo: 1, la: 2 }] }))
      .mockResolvedValueOnce(response({}, 503))
    await click('[title="Search sites"]')
    await typeText('.lyra-chat-search-input', 'Petra')
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    await click('.search-result-main')
    expect(document.querySelector('.lyra-chat-search-results [role=alert]')?.textContent).toMatch(/site/i)
    await click('.lyra-chat-search-header button')
    expect(document.querySelector('.lyra-chat-search-panel')).toBeNull()
  })

  it('surfaces a failed detail request from a linked site in a reply', async () => {
    fetchMock.mockResolvedValueOnce(answer('[Petra](site:00000000-0000-0000-0000-000000000001)'))
      .mockResolvedValueOnce(response({}, 503))
    await send('Tell me about Petra')
    await click('.lyra-site-chip')
    expect(document.querySelector('.lyra-site-chip-wrap [role=alert]')?.textContent).toMatch(/site/i)
  })

  it('stays open and says so when a linked empire cannot be loaded', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const onClose = vi.fn()
    const onOpenEmpirePopup = vi.fn().mockRejectedValueOnce(new Error('HTTP 503')).mockResolvedValueOnce(undefined)
    await act(async () => root!.unmount())
    await renderModal({ onClose, onOpenEmpirePopup })
    fetchMock.mockResolvedValueOnce(answer('The [Old Kingdom](empire:eg_old_kingdom) grew.'))
    await send('Who ruled?')
    await click('.lyra-empire-chip')
    expect(document.querySelector('.lyra-chat-error[role=alert]')?.textContent).toMatch(/empire/i)
    expect(onClose).not.toHaveBeenCalled()
    await click('.lyra-empire-chip')
    expect(document.querySelector('.lyra-chat-error')).toBeNull()
    expect(onClose).toHaveBeenCalledOnce()
    expect(onOpenEmpirePopup).toHaveBeenLastCalledWith('egyptian', 'eg_old_kingdom')
  })
})
