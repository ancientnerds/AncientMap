/**
 * The status light in Lyra's profile: red claims that she is offline, so a failed or
 * unfinished status read must not show it, nor the green of a running pipeline.
 *
 * @vitest-environment jsdom
 */

import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import LyraProfileModal from '../../LyraProfileModal'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null

afterEach(async () => {
  await act(async () => root?.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function statusLight(status: () => Response) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) =>
    url.endsWith('/news/lyra-status') ? status() : new Response('{}', { status: 503 })))
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<LyraProfileModal onClose={() => {}} />))
  return document.querySelector<HTMLElement>('.lyra-poster-led')!
}

it.each(['online', 'offline'])('shows the confirmed state %s', async status => {
  const light = await statusLight(() => new Response(JSON.stringify({ status })))
  expect(light.classList.contains('offline')).toBe(status === 'offline')
  expect(light.title).toContain(`Lyra is ${status}`)
  expect(light.style.background).toBe('')
})

it('shows neither offline nor online after a failed status read', async () => {
  const light = await statusLight(() => new Response('{}', { status: 503 }))
  expect(light.title).toBe('Lyra status unavailable')
  expect(light.classList.contains('offline')).toBe(false)
  expect(light.style.background).toBe('var(--text-dimmed)')
  expect(light.style.animation).toBe('none')
})
