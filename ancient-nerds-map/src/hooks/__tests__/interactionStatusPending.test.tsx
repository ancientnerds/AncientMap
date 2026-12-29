// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { storeAuthToken } from '../../contexts/authToken'
import { useSiteInteractions } from '../useSiteInteractions'

const id = '1f2e3d4c-5b6a-4789-8abc-ef0123456789'
let root: Root
let current: ReturnType<typeof useSiteInteractions>
let answerStatus: (response: Response) => void
/** What the server holds. A POST flips it, whatever the page shows. */
let server: { liked: boolean; bookmarked: boolean }
const posts = () => vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'POST')

function Interactions() {
  current = useSiteInteractions(id, { title: 'Delphi' })
  return null
}

beforeEach(async () => {
  server = { liked: true, bookmarked: true }
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method !== 'POST') return new Promise<Response>(resolve => { answerStatus = resolve })
    if (url.endsWith('/like')) return Response.json({ liked: server.liked = !server.liked, like_count: 7 })
    return Response.json({ bookmarked: server.bookmarked = !server.bookmarked })
  }))
  root = createRoot(document.createElement('div'))
})

afterEach(() => {
  act(() => root.unmount())
  storeAuthToken(null)
  localStorage.clear()
  vi.unstubAllGlobals()
})

it.each(['toggleLike', 'toggleBookmark'] as const)('never undoes a stored choice by %s before the status has answered', async toggle => {
  storeAuthToken('test')
  await act(async () => root.render(<Interactions />))
  expect(current.busy).toBe(true)
  expect(current.notice).toBeUndefined()
  await act(async () => current[toggle]())
  expect(posts()).toHaveLength(0)
  expect(server).toEqual({ liked: true, bookmarked: true })

  await act(async () => answerStatus(Response.json({ ...server, like_count: 8 })))
  expect(current).toMatchObject({ busy: false, liked: true, bookmarked: true, likeCount: 8 })
  await act(async () => current[toggle]())
  expect(posts()).toHaveLength(1)
  expect(current).toMatchObject(toggle === 'toggleLike'
    ? { liked: false, likeCount: 7, bookmarked: true } : { liked: true, likeCount: 8, bookmarked: false })
})

it('saves on this device while the public like count is still loading', async () => {
  await act(async () => root.render(<Interactions />))
  expect(current.busy).toBe(false)
  await act(async () => current.toggleBookmark())
  expect(current.bookmarked).toBe(true)
  await act(async () => answerStatus(Response.json({ liked: false, like_count: 7, bookmarked: false })))
  expect(current).toMatchObject({ bookmarked: true, likeCount: 7 })
})
