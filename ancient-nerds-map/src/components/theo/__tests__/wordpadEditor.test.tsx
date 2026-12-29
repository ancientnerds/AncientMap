/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { Editor } from '@tiptap/core'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../../../contexts/AuthContext'
import { AUTH_TOKEN_KEY, storeAuthToken } from '../../../contexts/authToken'
import TheoReportOverlay from '../TheoReportOverlay'
import TheoWordpadEditor from '../TheoWordpadEditor'
import type { Block } from '../WordpadBlock'

let root: Root
const send = vi.fn<(url: string, opts: RequestInit) => Promise<Response>>()
let review: { version: number; blocks: Block[] }
let loadBlocks: (opts: RequestInit) => Response

function block(id: string, content: string, state: Block['state'] = 'approved'): Block {
  return {
    block_id: id, content_hash: id, content, state, kind: 'paragraph',
    position: { segment_idx: 0, block_idx: 0 },
  }
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  // jsdom has no layout. The editor only asks for it to scroll to the cursor.
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList
  Range.prototype.getBoundingClientRect = () => new DOMRect()
  vi.stubGlobal('fetch', async (url: string, opts: RequestInit = {}) => {
    if (url.endsWith('/auth/me')) return Response.json({ username: 'owner' })
    if (url.endsWith('/blocks')) return loadBlocks(opts)
    return send(url, opts)
  })
  review = { version: 3, blocks: [block('a', 'First paragraph [1].\n\n'), block('b', 'Second paragraph [2].\n\n')] }
  loadBlocks = () => Response.json(review)
  storeAuthToken('test')
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  storeAuthToken(null)
  send.mockReset()
  vi.unstubAllGlobals()
})

async function open(props: Partial<Parameters<typeof TheoWordpadEditor>[0]> = {}) {
  await act(async () => root.render(
    <AuthProvider>
      <TheoWordpadEditor requestId="item" mdComponents={{}} onDiscard={vi.fn()} {...props} />
    </AuthProvider>,
  ))
}

const button = (label: string, within: ParentNode = document) =>
  [...within.querySelectorAll('button')].find(b => b.textContent?.includes(label) || b.title === label)!
const publishButton = () => document.querySelector<HTMLButtonElement>('.theo-approval-publish-btn')!
const blockOf = (text: string) =>
  [...document.querySelectorAll<HTMLElement>('.theo-wordpad-block')].find(b => b.textContent!.includes(text))!
const surface = (text: string) => blockOf(text).querySelector<HTMLElement & { editor: Editor }>('.tiptap')!

async function type(paragraph: string, added: string) {
  await act(async () => {
    const dom = surface(paragraph)
    dom.dispatchEvent(new FocusEvent('focus'))
    dom.editor.commands.insertContentAt(1, added)
  })
}
const leave = (paragraph: string) =>
  act(async () => { surface(paragraph).dispatchEvent(new FocusEvent('blur')) })
const click = (target: HTMLElement) => act(async () => target.click())

const sent = (call = 0) => JSON.parse(String(send.mock.calls[call][1].body))

/** The answer to a PATCH, released by the test. */
function pendingAnswer() {
  let release!: (response: Response) => void
  send.mockReturnValueOnce(new Promise(resolve => { release = resolve }))
  return (response: Response) => act(async () => release(response))
}

const renumbered = () => Response.json({
  version: 4,
  blocks: [block('a2', 'New First paragraph.\n\n', 'edited'), block('b2', 'Second paragraph [1].\n\n')],
})

it('keeps the site and video links of a table and of the references alive', async () => {
  const links = '[Ur](site:42) [Dig](lyra-video:abc:90)'
  review.blocks = [
    { ...block('t', `| ${links} |\n| --- |\n\n`), kind: 'table' },
    { ...block('r', '## References\n\n'), kind: 'heading' },
    block('l', `[1] ${links}\n`),
  ]
  await open()
  for (const part of ['.theo-wordpad-block', '.theo-wordpad-references']) {
    const hrefs = [...document.querySelectorAll(`${part} a`)].map(a => a.getAttribute('href'))
    expect(hrefs, part).toEqual(['site:42', 'lyra-video:abc:90'])
  }
})

it('publishes only once the open edit is saved', async () => {
  await open()
  expect(publishButton().disabled).toBe(false)

  await type('First', 'New ')
  expect(publishButton().disabled).toBe(true)
  const answer = pendingAnswer()
  await leave('First')
  expect(send).toHaveBeenCalledOnce()
  expect(publishButton().disabled).toBe(true)
  await answer(renumbered())

  expect(publishButton().disabled).toBe(false)
})

it('keeps publication blocked after a failed save and allows a retry', async () => {
  await open()
  await type('First', 'New ')
  send.mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
  await leave('First')

  expect(blockOf('First').textContent).toContain('503')
  expect(surface('First').textContent).toBe('New First paragraph [1].')
  expect(publishButton().disabled).toBe(true)

  send.mockResolvedValueOnce(renumbered())
  await leave('First')
  expect(sent(1)).toMatchObject({ block_id: 'a', state: 'edited', expected_version: 3 })
  expect(publishButton().disabled).toBe(false)
})

it('frees the paper when the failed edit is undone', async () => {
  await open()
  await type('First', 'New ')
  send.mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
  await leave('First')
  await act(async () => { surface('First').editor.commands.undo() })

  expect(blockOf('First').textContent).not.toContain('503')
  expect(publishButton().disabled).toBe(false)
})

it('blocks publication after a failed decision until one is stored', async () => {
  await open()
  send.mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
  await click(button('Reject', blockOf('Second')))
  expect(publishButton().disabled).toBe(true)

  // The reviewer may keep the earlier approval after all.
  send.mockResolvedValueOnce(Response.json({ ...review, version: 4 }))
  await click(button('Approve', blockOf('Second')))
  expect(sent(1)).toMatchObject({ block_id: 'b', state: 'approved' })
  expect(publishButton().disabled).toBe(false)
})

it('opens no second edit that the answer to the first would discard', async () => {
  await open()
  await type('First', 'New ')
  const answer = pendingAnswer()
  await leave('First')

  // The answer renumbers the second paragraph and so replaces its editor.
  expect(surface('Second').editor.isEditable).toBe(false)
  expect(surface('First').editor.isEditable).toBe(false)
  expect(button('Reject', blockOf('Second')).disabled).toBe(true)
  await answer(renumbered())

  expect(surface('Second').editor.isEditable).toBe(true)
  expect(button('Reject', blockOf('Second')).disabled).toBe(false)
})

it('waits with edits until the hidden dividers are approved', async () => {
  const divider = { ...block('hr', '---\n\n', 'pending'), kind: 'hr' as const }
  review.blocks.splice(1, 0, divider)
  const answer = pendingAnswer()
  await open()
  expect(sent()).toMatchObject({ block_id: 'hr', state: 'approved', expected_version: 3 })
  // A decision sent now would name the same version and be refused.
  expect(surface('First').editor.isEditable).toBe(false)
  expect(button('Reject', blockOf('First')).disabled).toBe(true)

  await answer(Response.json({ version: 4, blocks: review.blocks.map(b => ({ ...b, state: 'approved' })) }))
  expect(surface('First').editor.isEditable).toBe(true)
  expect(publishButton().disabled).toBe(false)
})

it('keeps the editor open while a save is unanswered', async () => {
  const onDiscard = vi.fn()
  await open({ onDiscard })
  await type('First', 'New ')
  const answer = pendingAnswer()
  await leave('First')
  await click(button('Exit editor'))
  expect(onDiscard).not.toHaveBeenCalled()

  await answer(new Response('unavailable', { status: 503 }))
  await click(button('Exit editor'))
  expect(onDiscard).toHaveBeenCalledOnce()
})

it('names the reviewed version and allows neither edits nor a second publication meanwhile', async () => {
  await open()
  const answer = pendingAnswer()
  await click(publishButton())

  expect(send.mock.calls[0][0]).toBe('/api/theo/research/item/publish?expected_version=3')
  expect(surface('First').editor.isEditable).toBe(false)
  await answer(new Response('Stale version 3; current is 4', { status: 409 }))
  expect(document.querySelector('[role=alert]')?.textContent).toContain('current is 4')
  expect(surface('First').editor.isEditable).toBe(true)

  const published = pendingAnswer()
  await click(publishButton())
  vi.stubGlobal('location', { href: '' })
  await published(Response.json({ status: 'published', slug: 'trilithon' }))
  expect(window.location.href).toBe('/research/trilithon')
  expect(publishButton().disabled).toBe(true)
  expect(surface('First').editor.isEditable).toBe(false)
})

it('shows the stored text of an edited block', async () => {
  review.blocks[0] = { ...block('a', 'Stored text [1].\n\n', 'edited'), edited_content: 'Submitted text [7].' }
  await open()
  expect(document.body.textContent).toContain('Stored text [1].')
  expect(document.body.textContent).not.toContain('Submitted')
})

it.each([
  'About 1\u00a0000 tonnes [1].',
  '- one\n- two\n\n- three',
  '* starred\n* items',
  '> one\n>\n> two',
  'Two  spaces.',
])('sends nothing when %j was opened but not edited', async content => {
  review.blocks[0] = block('a', content)
  await open()
  const dom = document.querySelector<HTMLElement>('.tiptap')!
  await act(async () => {
    dom.dispatchEvent(new FocusEvent('focus'))
    dom.dispatchEvent(new FocusEvent('blur'))
  })
  expect(send).not.toHaveBeenCalled()
  expect(publishButton().disabled).toBe(false)
})

it.each([
  ['space', ' '],
  ['line break', { type: 'hardBreak' }],
])('neither saves nor locks for a %s left at the end', async (_name, added) => {
  await open()
  const { editor } = surface('First')
  await act(async () => { editor.commands.insertContentAt(editor.state.doc.child(0).nodeSize - 1, added) })
  await leave('First')

  expect(send).not.toHaveBeenCalled()
  expect(publishButton().disabled).toBe(false)
  expect(surface('Second').editor.isEditable).toBe(true)
})

it('shows the stored text and frees the paper when a save leaves the block as it was', async () => {
  await open()
  await act(async () => {
    const { editor } = surface('First')
    editor.commands.insertContentAt({ from: 18, to: 19 }, '2')
  })
  expect(surface('First').textContent).toBe('First paragraph [2].')
  // The other reference is cited first now, so the server numbers it 1.
  send.mockResolvedValueOnce(Response.json({
    version: 4,
    blocks: [block('a', 'First paragraph [1].\n\n', 'edited'), block('b2', 'Second paragraph [1].\n\n')],
  }))
  await leave('First')
  expect(sent().content).toBe('First paragraph [2].')

  expect(surface('First').textContent).toBe('First paragraph [1].')
  expect(publishButton().disabled).toBe(false)
  expect(surface('Second').editor.isEditable).toBe(true)
  await leave('First')
  expect(send).toHaveBeenCalledOnce()
})

it('leaves the text of an identical paragraph alone when the first of the two is edited', async () => {
  review.blocks = [block('same', 'Same words.\n\n'), block('same-1', 'Same words.\n\n')]
  await open()
  await type('Same', 'New ')
  // The id of the edited paragraph passes to its twin.
  send.mockResolvedValueOnce(Response.json({
    version: 4, blocks: [block('new', 'New Same words.\n\n', 'edited'), block('same', 'Same words.\n\n')],
  }))
  await leave('Same')
  expect([...document.querySelectorAll('.tiptap')].map(el => el.textContent)).toEqual(['New Same words.', 'Same words.'])
  expect(publishButton().disabled).toBe(false)
})

/** Another tab drops the expired login, then the same reviewer signs in there. */
async function renewLogin() {
  for (const token of [null, 'renewed']) {
    await act(async () => {
      if (token) localStorage.setItem(AUTH_TOKEN_KEY, token)
      else localStorage.removeItem(AUTH_TOKEN_KEY)
      window.dispatchEvent(new StorageEvent('storage', { key: AUTH_TOKEN_KEY }))
    })
  }
}

it('keeps an edit refused for an expired login until the reviewer has signed in again', async () => {
  await open()
  await type('First', 'New ')
  send.mockResolvedValueOnce(new Response('Token expired', { status: 401 }))
  await leave('First')
  await renewLogin()
  expect(surface('First').textContent).toBe('New First paragraph [1].')

  send.mockResolvedValueOnce(renumbered())
  await leave('First')
  expect(send.mock.calls[1][1].headers).toMatchObject({ Authorization: 'Bearer renewed' })
  expect(sent(1).content).toBe('New First paragraph [1].')
  expect(publishButton().disabled).toBe(false)
})

it('loads the blocks once an expired login is renewed', async () => {
  loadBlocks = opts => new Headers(opts.headers).get('Authorization') === 'Bearer renewed'
    ? Response.json(review) : new Response(null, { status: 401 })
  await open()
  expect(document.body.textContent).toContain('Failed to load blocks')
  await renewLogin()
  expect(surface('First').textContent).toBe('First paragraph [1].')
})

it('keeps the links to sites and videos when a word changes', async () => {
  const text = 'the [Trilithon](site:abc), [a talk](youtube:dQw4) and [a clip](lyra-video:x1) [1].'
  review.blocks[0] = block('a', text)
  await open()
  send.mockResolvedValueOnce(renumbered())
  await type('Trilithon', 'See ')
  await leave('Trilithon')
  expect(sent().content).toBe(`See ${text}`)
})

it('formats nothing while the focused editor is locked or gone', async () => {
  await open()
  await type('First', 'New ')
  expect(button('Bold').disabled).toBe(false)
  const answer = pendingAnswer()
  await leave('First')
  expect(button('Bold').disabled).toBe(true)

  await answer(renumbered())
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)) })
  expect(button('Bold').disabled).toBe(true)
})

it('returns from the editor to the report as it was saved', async () => {
  const result = {
    report: 'First paragraph [1].\n\nSecond paragraph [2].\n\n',
    sites_found: 0, tools_used: 0, total_tokens: 0, duration_ms: 0,
  }
  const onReportChange = vi.fn()
  await act(async () => root.render(
    <AuthProvider>
      <TheoReportOverlay requestId="item" isOwner initialEditing question="Baalbek" result={result}
        pipelineTrace={null} durationMs={0} sitesFound={0} toolsUsed={0} onClose={vi.fn()}
        onReportChange={onReportChange} />
    </AuthProvider>,
  ))
  await vi.waitFor(async () => {
    await act(async () => {})
    expect(document.querySelector('.tiptap')).not.toBeNull()
  })
  expect(onReportChange).not.toHaveBeenCalled()

  await type('First', 'New ')
  const answer = pendingAnswer()
  await leave('First')
  expect(button('✕').disabled).toBe(true)
  await answer(renumbered())
  expect(button('✕').disabled).toBe(false)
  await click(button('Exit editor'))

  const saved = 'New First paragraph.\n\nSecond paragraph [1].\n\n'
  expect(onReportChange).toHaveBeenCalledExactlyOnceWith(saved)
  expect(document.querySelector('.theo-report-body')?.textContent).toContain('New First paragraph.')
})
