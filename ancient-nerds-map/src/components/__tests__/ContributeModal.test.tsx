/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { OfflineProvider } from '../../contexts/OfflineContext'
import { OfflineFetch } from '../../services/OfflineFetch'
import type { QueuedContribution } from '../../services/OfflineStorage'
import { SocialLinks } from '../Globe/panels/SocialLinks'
import ContributeModal from '../ContributeModal'

// Keep the real queue, provider and modal. Substitute the browser's IDB boundary.
const records = new Map<string, QueuedContribution>()
const store = {
  get: async (id: string) => records.get(id),
  put: async (record: QueuedContribution) => records.set(record.id, record),
  delete: async (id: string) => records.delete(id),
}
vi.mock('idb', () => ({
  openDB: async () => ({
    get: async () => undefined,
    getAllFromIndex: async () => [...records.values()],
    put: async (_: string, record: QueuedContribution) => store.put(record),
    transaction: () => ({ store, done: Promise.resolve() }),
  }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
let online = true
let verify: (token: string) => void
const post = vi.fn<typeof fetch>()
const props = {
  onClose: vi.fn(), onEnableMapPicker: vi.fn(), onClearCoords: vi.fn(),
  isMapPickerActive: false, hoverCoords: null, wasMapPickerCancelled: false,
}
const draft: QueuedContribution = {
  id: '293bfc24-c8bc-4503-ab96-e14deca41cf8', status: 'pending', retryCount: 0,
  createdAt: '2026-01-02T00:00:00Z',
  formData: { name: 'Field survey', country: 'Peru', siteType: 'Temple', lat: 0, lon: -12,
    description: 'Standing stone', sourceUrl: 'https://example.org/stone' },
}

async function open(isOpen = true) {
  await act(async () => root.render(
    <OfflineProvider>
      <SocialLinks onContributeClick={() => {}} />
      <ContributeModal {...props} isOpen={isOpen} />
    </OfflineProvider>,
  ))
  await act(async () => { await vi.advanceTimersByTimeAsync(150) })
}

function enter(selector: string, value: string) {
  const field = document.querySelector(selector)!
  expect(field, selector).toBeTruthy()
  act(() => {
    const prototype = field instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
    Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}
const coordinates = '.site-form-coord-wrapper input'
const submit = () => document.querySelector<HTMLButtonElement>('.contribute-submit-btn')!
const resume = () => enter('select[aria-label="Saved contributions"]', draft.id)

beforeEach(() => {
  vi.useFakeTimers()
  online = true
  OfflineFetch.setOfflineMode(false)
  vi.spyOn(navigator, 'onLine', 'get').mockImplementation(() => online)
  vi.stubGlobal('fetch', post.mockReset())
  document.head.appendChild(document.createElement('script')).id = 'turnstile-script'
  window.turnstile = {
    render: vi.fn((_element, options) => {
      verify = options.callback as (token: string) => void
      return 'widget'
    }),
    remove: vi.fn(), reset: vi.fn(),
  }
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  container.remove()
  document.getElementById('turnstile-script')?.remove()
  delete window.turnstile
  records.clear()
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

it('rejects missing and cleared coordinates before saving offline and never claims unsaved edits are saved', async () => {
  online = false
  OfflineFetch.setOfflineMode(true)
  await open()
  enter('.site-form-input', 'My site')
  await act(async () => { await vi.advanceTimersByTimeAsync(600) })
  expect(document.querySelector('.form-saved-indicator')).toBeNull()
  await act(async () => submit().click())
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/coordinates/i)
  enter(coordinates, '1.23,-4.56')
  enter(coordinates, '')
  await act(async () => submit().click())
  expect(records.size).toBe(0)
  expect(post).not.toHaveBeenCalled()
})

it('saves on this device only and lets the user reconnect and resume with fresh verification', async () => {
  online = false
  OfflineFetch.setOfflineMode(true)
  await open()
  enter('.site-form-input', 'Survey')
  enter(coordinates, '0, -12')
  await act(async () => submit().click())
  expect(records.size).toBe(1)
  expect(document.body.textContent).not.toMatch(/automatically/)
  expect(window.turnstile?.render).not.toHaveBeenCalled()
  expect(document.querySelector('.contribute-btn')?.textContent).toContain('1')
  await open(false)
  online = true
  act(() => { window.dispatchEvent(new Event('online')) })
  await open()
  enter('select[aria-label="Saved contributions"]', [...records.keys()][0])
  const connect = [...document.querySelectorAll('button')].find(btn => btn.textContent?.includes('Go online'))
  expect(connect).toBeDefined()
  act(() => connect!.click())
  expect(window.turnstile?.render).toHaveBeenCalled()
  expect(submit().disabled).toBe(true)
  expect(post).not.toHaveBeenCalled()
})

it('recovers legacy drafts without coordinates and retains corrections across failures and lost acknowledgements', async () => {
  records.set(draft.id, { ...draft, formData: { ...draft.formData, lat: null, lon: null } })
  await open()
  act(() => verify('old'))
  resume()
  expect(submit().disabled).toBe(true)
  expect(document.querySelector<HTMLInputElement>('.site-form-input')?.value).toBe(draft.formData.name)
  act(() => verify('first'))
  await act(async () => submit().click())
  expect(post).not.toHaveBeenCalled()
  expect(document.querySelector('[role=alert]')?.textContent).toMatch(/coordinates/i)
  enter(coordinates, '0, -12')
  post.mockRejectedValueOnce(new Error('offline'))
  await act(async () => submit().click())
  expect(records.get(draft.id)?.formData).toEqual(draft.formData)
  expect(submit().disabled).toBe(true)
  await open(false)
  await open()
  act(() => verify('second'))
  post.mockResolvedValueOnce(Response.json({ success: true, id: 'unrelated', submission_id: 'wrong' }))
  await act(async () => submit().click())
  expect(records.size).toBe(1)
  expect(document.querySelector('[role=alert]')).toBeTruthy()
  localStorage.setItem('an_auth_token', 'current-login')
  act(() => verify('third'))
  post.mockResolvedValueOnce(Response.json({ success: true, id: 'receipt', submission_id: draft.id }))
  await act(async () => { submit().click(); submit().click() })
  expect(post).toHaveBeenCalledTimes(3)
  expect(post.mock.calls[0][1]?.headers).not.toHaveProperty('Authorization')
  const [url, options] = post.mock.calls[2]
  expect(url).toBe('/api/contributions/')
  expect(options?.headers).toHaveProperty('Authorization', 'Bearer current-login')
  expect(JSON.parse(String(options?.body))).toMatchObject({
    name: draft.formData.name, lat: 0, lon: -12, site_type: 'Temple', country: 'Peru',
    source_url: draft.formData.sourceUrl, submission_id: draft.id, turnstile_token: 'third',
  })
  expect(records.size).toBe(0)
  expect(document.querySelector('.contribute-success')?.textContent).toMatch(/founder review/i)
  expect(document.body.textContent).not.toMatch(/public Radar/)
})

it('does not delete a newer edit in another tab when a receipt arrives', async () => {
  records.set(draft.id, draft)
  await open()
  resume()
  act(() => verify('fresh'))
  post.mockImplementationOnce(async () => {
    records.set(draft.id, { ...draft, revision: 99, formData: { ...draft.formData, name: 'New edit' } })
    return Response.json({ success: true, id: 'receipt', submission_id: draft.id })
  })
  await act(async () => submit().click())
  expect(records.get(draft.id)?.formData.name).toBe('New edit')
  expect(document.querySelector('.contribute-success')?.textContent).toMatch(/saved copy/i)
})
