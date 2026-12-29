/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { SiteData } from '../../../data/sites'
import SiteChip from '../SiteChip'

vi.mock('../../SiteCard', () => ({ SiteCard: ({ site }: { site: SiteData }) => <p>{site.title}</p> }))

const HOVER_MS = 300
const LEAVE_MS = 200

let root: Root
/** Requests in the order they were sent, each open until the test answers it. */
let requests: { id: string; answer: () => Promise<void> }[]

const preview = () => document.querySelector('.lyra-site-preview')
const move = (type: 'mouseover' | 'mouseout', selector: string) => act(async () => {
  document.querySelector(selector)!.dispatchEvent(new MouseEvent(type, { bubbles: true }))
})
const enter = (selector = '.lyra-site-chip') => move('mouseover', selector)
const leave = (selector = '.lyra-site-chip') => move('mouseout', selector)
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const show = (siteId: string) => act(async () => {
  root.render(<SiteChip siteId={siteId} onOpenPopup={() => {}}>{siteId}</SiteChip>)
})

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  requests = []
  vi.stubGlobal('fetch', vi.fn((url: string) => new Promise<Response>(resolve => {
    const id = url.split('/').pop()!
    requests.push({ id, answer: () => act(async () => resolve(Response.json({ id, name: 'Site ' + id, lat: 1, lon: 2 }))) })
  })))
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('does not open a preview when the answer arrives after the pointer left', async () => {
  await show('left')
  await enter()
  await wait(HOVER_MS)
  await leave()
  await wait(LEAVE_MS)
  await requests[0].answer()
  expect(preview()).toBeNull()
})

it('does not show the previous site when the link changes before the answer', async () => {
  await show('before')
  await enter()
  await wait(HOVER_MS)
  await show('after')
  await requests[0].answer()
  expect(preview()).toBeNull()
})

it('closes the preview of the previous site when the link changes', async () => {
  await show('shown')
  await enter()
  await wait(HOVER_MS)
  await requests[0].answer()
  expect(preview()?.textContent).toBe('Site shown')
  await show('next')
  expect(preview()).toBeNull()
})

it('sends no request for a chip that disappeared during the hover delay', async () => {
  await show('gone')
  await enter()
  await act(async () => root.render(null))
  await wait(HOVER_MS)
  expect(requests).toEqual([])
})

it('opens the preview for a pointer that came back while the site was loading', async () => {
  await show('back')
  await enter()
  await wait(HOVER_MS)
  await leave()
  await enter()
  await requests[0].answer()
  await wait(LEAVE_MS)
  expect(preview()?.textContent).toBe('Site back')
})

it('stays open while the pointer is on the preview and closes when it leaves', async () => {
  await show('card')
  await enter()
  await wait(HOVER_MS)
  await requests[0].answer()
  await leave()
  await enter('.lyra-site-preview')
  await wait(LEAVE_MS)
  expect(preview()?.textContent).toBe('Site card')
  await leave('.lyra-site-preview')
  await wait(LEAVE_MS)
  expect(preview()).toBeNull()
})
