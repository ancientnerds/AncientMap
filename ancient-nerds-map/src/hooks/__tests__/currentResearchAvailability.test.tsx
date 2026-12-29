// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import LiveResearchPanel from '../../components/theo/LiveResearchPanel'

const response = (queued: number) => Response.json({
  running: null, queued_batch: queued, last_published: null,
})
let root: Root
let container: HTMLDivElement
const render = () => act(async () => root.render(<LiveResearchPanel />))
const poll = () => act(async () => { await vi.advanceTimersToNextTimerAsync() })

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn())
  container = document.createElement('div')
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('hides stale research when a poll fails and shows the next live answer', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response(7))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(response(4))
  await render()
  expect(container.textContent).toContain('7 topics')
  await poll()
  expect(container.textContent).toBe('')
  await poll()
  expect(container.textContent).toContain('4 topics')
})

it('ignores a late response from a previous poll', async () => {
  let finish!: (response: Response) => void
  vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValueOnce(response(2))
  await render()
  await poll()
  await act(async () => finish(response(7)))
  expect(container.textContent).toContain('2 topics')
})
