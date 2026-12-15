/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { storeAuthToken } from '../../contexts/authToken'
import { setLocalBookmark } from '../../hooks/useLocalBookmarks'
import LocalBookmarks from '../LocalBookmarks'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const id = '1f2e3d4c-5b6a-4789-8abc-ef0123456789'
const container = document.createElement('div')
afterEach(() => {
  localStorage.clear()
  vi.restoreAllMocks()
})

it('links to the canonical record, hides device history in SSR and accounts, and supports removal', async () => {
  expect(setLocalBookmark(id, { title: 'Delphi', country: 'Greece' })).toBe(true)
  expect(renderToString(<LocalBookmarks />)).toBe('')
  const root = createRoot(container)
  try {
    await act(async () => root.render(<LocalBookmarks />))
    expect(container.querySelector('a')?.getAttribute('href')).toBe('/sites/greece/delphi-1f2e3d4c')
    act(() => storeAuthToken('test'))
    expect(container.textContent).toBe('')
    expect(setLocalBookmark(id)).toBe(false)
    act(() => storeAuthToken(null))
    expect(container.textContent).toContain('Delphi')
    act(() => container.querySelector('button')!.click())
    expect(container.textContent).toBe('')
  } finally {
    act(() => root.unmount())
  }
})

it('does not silently overwrite an unreadable saved list', () => {
  localStorage.setItem('an_local_bookmarks', 'damaged')
  expect(setLocalBookmark(id, { title: 'Delphi' })).toBe(false)
  expect(localStorage.getItem('an_local_bookmarks')).toBe('damaged')
})
