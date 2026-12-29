/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { UnifiedGalleryItem } from '../../types'
import { WebcamStreamOverlay } from '../WebcamStreamOverlay'

const hls = vi.hoisted(() => ({ supported: true }))
vi.mock('hls.js', () => ({
  default: class {
    static Events = { MANIFEST_PARSED: 'parsed', ERROR: 'error' }
    static isSupported = () => hls.supported
    private parsed?: () => void
    on(event: string, handler: () => void) { if (event === 'parsed') this.parsed = handler }
    loadSource() {}
    attachMedia() { this.parsed?.() }
    destroy() {}
  },
}))

const item = {
  id: 'cam', title: 'Forum', source: 'skylinewebcams',
  original: { pageUrl: 'https://example.org/cam', timezone: 'Europe/Rome', region: 'Rome', flag: 'it' },
} as unknown as UnifiedGalleryItem

let root: Root
const play = vi.fn<() => Promise<void>>()
const refuse = (name: string) => play.mockRejectedValue(new DOMException('refused', name))
const message = () => document.querySelector('.webcam-stream-error')?.textContent
const open = () => act(async () => root.render(<WebcamStreamOverlay item={item} onClose={() => {}} />))

beforeEach(() => {
  hls.supported = true
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ stream_url: '/live.m3u8' })))
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(play)
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe')
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  play.mockReset()
})

it.each([['hls.js', true], ['native', false]])('says that the browser blocked %s playback', async (_player, supported) => {
  hls.supported = supported
  refuse('NotAllowedError')
  await open()
  expect(play).toHaveBeenCalled()
  expect(message()).toMatch(/blocked/i)
  expect(document.querySelector('.webcam-stream-loading')).toBeNull()
})

it('reports a stream the native player cannot play', async () => {
  hls.supported = false
  refuse('NotSupportedError')
  await open()
  expect(message()).toBe('Stream playback failed')
})

it('keeps the picture when a new load only interrupted the first play request', async () => {
  refuse('AbortError')
  await open()
  expect(play).toHaveBeenCalled()
  expect(message()).toBeUndefined()
})

it('shows no message while the stream plays', async () => {
  play.mockResolvedValue()
  await open()
  expect(message()).toBeUndefined()
})
