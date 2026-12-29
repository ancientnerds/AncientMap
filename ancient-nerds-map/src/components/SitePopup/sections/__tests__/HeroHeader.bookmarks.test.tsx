/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { storeAuthToken } from '../../../../contexts/authToken'
import { HeroHeader } from '../HeroHeader'
import HamburgerNav from '../../../layout/HamburgerNav'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const id = '1f2e3d4c-5b6a-4789-8abc-ef0123456789'
const header = (sourceId = 'ancient_nerds', siteId = id) => (
  <HeroHeader
    title="Delphi" sourceId={sourceId} country="Greece" siteId={siteId}
    sourceInfo={undefined} sourceName="" sourceColor="" category=""
    period="" catColor="" periodColor="" titleCopied={false} onTitleCopy={() => {}}
  />
)
const request = vi.fn<typeof fetch>()
const status = (bookmarked = false) => Response.json({ liked: false, like_count: 7, bookmarked })
let container: HTMLDivElement
let root: Root
const bookmark = () => container.querySelector<HTMLButtonElement>('.hero-bookmark-btn')!
const render = (source?: string, site?: string) => act(async () => root.render(header(source, site)))

beforeEach(() => {
  container = document.createElement('div')
  root = createRoot(container)
  vi.stubGlobal('fetch', request.mockReset().mockImplementation(async () => status()))
})

afterEach(() => {
  act(() => root.unmount())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
  history.replaceState(null, '', '/')
})

it('saves curated sites on this device, restores after remount and never sends the bookmark', async () => {
  await render()
  expect(bookmark().getAttribute('aria-label')).toMatch(/this device/)
  await act(async () => bookmark().click())
  expect(bookmark().getAttribute('aria-pressed')).toBe('true')
  expect(container.querySelector('[role=status]')?.textContent).toMatch(/saved on this device/i)
  await act(async () => root.render(null))
  await render()
  expect(bookmark().getAttribute('aria-pressed')).toBe('true')
  expect(renderToString(header())).not.toContain('aria-pressed="true"')
  await act(async () => bookmark().click())
  expect(bookmark().getAttribute('aria-pressed')).toBe('false')
  expect(request.mock.calls.every(([, options]) => options?.method !== 'POST')).toBe(true)
})

it('does not offer local saves on other sources', async () => {
  await render('lyra')
  expect(bookmark()).toBeNull()
})

it('announces blocked storage without showing a successful save', async () => {
  await render()
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
  expect(bookmark().getAttribute('aria-label')).toMatch(/this device/)
  await act(async () => bookmark().click())
  expect(bookmark().getAttribute('aria-pressed')).toBe('false')
  expect(container.querySelector('[role=alert]')?.textContent).toMatch(/browser/i)
})

it('keeps server state after a failed POST and only shows confirmed changes', async () => {
  storeAuthToken('one')
  await render()
  request.mockResolvedValueOnce(new Response('', { status: 503 }))
  await act(async () => bookmark().click())
  expect(bookmark().classList.contains('active')).toBe(false)
  expect(container.querySelector('[role=alert]')?.textContent).toMatch(/bookmark/i)
  request.mockResolvedValueOnce(Response.json({ bookmarked: true }))
  await act(async () => bookmark().click())
  expect(bookmark().getAttribute('aria-pressed')).toBe('true')
  expect(request.mock.calls[2][1]?.headers).toHaveProperty('Authorization', 'Bearer one')
  await act(async () => storeAuthToken(null))
  expect(bookmark().getAttribute('aria-pressed')).toBe('false')
})

it('ignores status replies from another account after a login change', async () => {
  storeAuthToken('first')
  let delayed!: (response: Response) => void
  request.mockImplementationOnce(() => new Promise(resolve => { delayed = resolve }))
  await render()
  await act(async () => storeAuthToken('second'))
  await act(async () => delayed(status(true)))
  expect(bookmark().classList.contains('active')).toBe(false)
  expect(request.mock.calls[1][1]?.headers).toHaveProperty('Authorization', 'Bearer second')
})

it.each(['like', 'bookmark'])('sends no %s before the status and keeps the other interaction afterwards', async action => {
  storeAuthToken('current')
  let delayed!: (response: Response) => void
  request.mockImplementationOnce(() => new Promise(resolve => { delayed = resolve }))
  await render()
  const like = container.querySelector<HTMLButtonElement>('.hero-like-btn')!
  const click = () => act(async () => (action === 'like' ? like : bookmark()).click())
  await click()
  expect(request).toHaveBeenCalledTimes(1)
  await act(async () => delayed(Response.json({
    liked: action === 'bookmark', like_count: 7, bookmarked: action === 'like',
  })))
  request.mockResolvedValueOnce(Response.json(action === 'like'
    ? { liked: true, like_count: 8 } : { bookmarked: true }))
  await click()
  expect(bookmark().getAttribute('aria-pressed')).toBe('true')
  expect(like.getAttribute('aria-pressed')).toBe('true')
  expect(like.textContent).toBe(action === 'like' ? '8' : '7')
})

it('preserves only a valid globe focus fragment when signing in', async () => {
  history.replaceState(null, '', '/globe.html?map=1#focus=' + id)
  await act(async () => root.render(<HamburgerNav />))
  const menu = container.querySelector<HTMLButtonElement>('.hamburger-btn')!
  const target = () => new URL(container.querySelector<HTMLAnchorElement>('a[href*="return_to"]')!.href)
  act(() => menu.click())
  expect(target().searchParams.get('return_to')).toBe('/globe.html?map=1#focus=' + id)
  act(() => menu.click())
  history.replaceState(null, '', '/globe.html#private-fragment')
  act(() => menu.click())
  expect(target().searchParams.get('return_to')).toBe('/globe.html')
})
