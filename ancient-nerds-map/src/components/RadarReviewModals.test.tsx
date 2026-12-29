/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { ApproveModal, MergeModal } from './RadarReviewModals'

let root: Root
const search = vi.fn()

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', search.mockReset())
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function type(input: HTMLInputElement, text: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, text)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function startSearch() {
  await act(async () => root.render(
    <MergeModal itemName="Petra" nearbyAnSite={null} onMerge={vi.fn()} onClose={vi.fn()} />,
  ))
  await act(async () => { await vi.advanceTimersByTimeAsync(300) })
  return document.querySelector('input')!
}

function result() {
  return Response.json({ sites: [{ id: 'old', n: 'Petra', s: 'db', c: 'Jordan', la: 30, lo: 35 }] })
}

it('removes previous merge targets when the next search fails', async () => {
  search.mockResolvedValueOnce(result()).mockResolvedValueOnce(new Response(null, { status: 503 }))
  const field = await startSearch()
  expect(document.querySelector('.radar-merge-result')?.textContent).toContain('Petra')
  await type(field, 'Giza')
  await act(async () => { await vi.advanceTimersByTimeAsync(300) })
  expect(document.querySelector('.radar-merge-result')).toBeNull()
  expect(document.querySelector('[role=alert]')).not.toBeNull()
})

it('never offers an old target after the query was cleared', async () => {
  let finish!: (r: Response) => void
  search.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
  const field = await startSearch()
  await type(field, '')
  await act(async () => { await vi.advanceTimersByTimeAsync(300) })
  await act(async () => finish(result()))
  expect(document.querySelector('.radar-merge-result')).toBeNull()
})

it.each([null, 0])('keeps a nearby match with distance %s distinct in both reviews', async distance => {
  const nearby = { site_id: 'p', name: 'Existing Petra', distance_km: distance }
  const item = {
    id: 'candidate', display_name: 'Petra', lat: 30, lon: 35, country: 'Jordan', site_type: 'City',
    period_name: null, period_start: null, period_end: null,
    description: 'A'.repeat(50), nearby_an_site: nearby,
  }
  await act(async () => root.render(<>
    <ApproveModal item={item} onSubmit={vi.fn()} onClose={vi.fn()} />
    <MergeModal itemName="Petra" nearbyAnSite={nearby} onMerge={vi.fn()} onClose={vi.fn()} />
  </>))
  const text = document.body.textContent!
  expect(text.match(/Existing Petra/g)).toHaveLength(2)
  if (distance == null) expect(text).not.toContain(' km')
  else expect(text.match(/0 km/g)).toHaveLength(2)
})

it('does not silently submit invalid period overrides as null', async () => {
  const onSubmit = vi.fn().mockResolvedValue(null)
  const item = {
    id: 'candidate', display_name: 'Petra', lat: 30, lon: 35, country: 'Jordan',
    site_type: 'City', period_name: null, period_start: null, period_end: null,
    description: 'A'.repeat(50), nearby_an_site: null,
  }
  await act(async () => root.render(<ApproveModal item={item} onSubmit={onSubmit} onClose={vi.fn()} />))
  const [start, end] = document.querySelectorAll<HTMLInputElement>('input[inputmode=numeric]')
  const submit = document.querySelector<HTMLButtonElement>('.radar-modal-confirm')!
  await type(start, '400 BCE')
  expect(submit.disabled).toBe(true)
  expect(document.querySelector('.radar-modal-error')).not.toBeNull()
  await type(start, '-400')
  await type(end, '0')
  await act(async () => submit.click())
  expect(onSubmit).toHaveBeenCalledWith({ period_start: -400, period_end: 0 })
})
