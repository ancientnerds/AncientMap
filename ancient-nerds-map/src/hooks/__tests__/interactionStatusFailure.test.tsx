// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { storeAuthToken } from '../../contexts/authToken'
import { useSiteInteractions } from '../useSiteInteractions'

let root: Root
let current: ReturnType<typeof useSiteInteractions>
function Interactions({ id }: { id: string }) {
  current = useSiteInteractions(id, { title: 'Delphi' })
  return null
}
const render = (id: string) => act(async () => root.render(<Interactions id={id} />))

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn())
  root = createRoot(document.createElement('div'))
})

afterEach(() => {
  act(() => root.unmount())
  storeAuthToken(null)
  localStorage.clear()
  vi.unstubAllGlobals()
})

it.each([503, 200])('reports an unavailable account status (HTTP %s) and prevents blind toggles', async code => {
  storeAuthToken('test')
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({}, { status: code }))
    .mockResolvedValueOnce(Response.json({ liked: true, like_count: 7, bookmarked: true }))
  await render('first')
  expect(current.notice?.error).toBe(true)
  expect(current.busy).toBe(true)
  await act(async () => current.toggleBookmark())
  expect(fetch).toHaveBeenCalledTimes(1)
  await render('second')
  expect(current.notice).toBeUndefined()
  expect(current.busy).toBe(false)
  expect(current.bookmarked).toBe(true)
})

it('allows device bookmarks despite a failed public like count', async () => {
  vi.mocked(fetch).mockRejectedValueOnce(new TypeError('offline'))
  await render('1f2e3d4c-5b6a-4789-8abc-ef0123456789')
  await act(async () => current.toggleBookmark())
  expect(current.bookmarked).toBe(true)
  expect(current.notice?.error).toBe(false)
})
