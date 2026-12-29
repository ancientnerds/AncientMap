/** @vitest-environment jsdom */
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import ArticlesPage from './ArticlesPage'
import ResearchPaperPage from './ResearchPaperPage'

let article = false
vi.mock('../seo/RouteContext', () => ({
  useRoute: () => ({ type: article ? 'article' : 'research', title: 'Petra', slug: 'petra', body_html: '' }),
}))
vi.mock('../hooks/useIsFounder', () => ({ useIsFounder: () => false }))
vi.mock('../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../components/analytics/PageOpen', () => ({ PageOpen: () => null }))
vi.mock('../components/theo/useEvidenceHashScroll', () => ({ useEvidenceHashScroll: () => {} }))
vi.mock('../components/theo/PaperArticle', () => ({ default: ({ actions }: { actions: ReactNode }) => actions }))
vi.mock('../components/news/JournalArticle', () => ({ default: ({ actions }: { actions: ReactNode }) => actions }))

let root: Root
const play = vi.fn()
const writeText = vi.fn()
const mediaActions = new Map<string, () => void>()
const mediaSession = { playbackState: 'none', setActionHandler: (name: string, handler: () => void) => mediaActions.set(name, handler) }

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('alert', vi.fn())
  vi.stubGlobal('navigator', { clipboard: { writeText }, mediaSession })
  vi.stubGlobal('MediaMetadata', class {})
  vi.stubGlobal('Audio', class extends EventTarget {
    play = play
    pause() { this.dispatchEvent(new Event('pause')) }
  })
  vi.stubGlobal('fetch', async () => Response.json({ has_audio: true, audio_url: '/test.mp3' }))
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  mediaActions.clear()
  play.mockReset()
  writeText.mockReset()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function render(journal = false) {
  article = journal
  await act(async () => root.render(article ? <ArticlesPage /> : <ResearchPaperPage />))
}

async function click(title: string) {
  await act(async () => document.querySelector<HTMLElement>('[title="' + title + '"]')!.click())
}

it('does not show playback or poll progress after a rejected play request', async () => {
  const denied = Promise.reject(new Error('Playback denied'))
  void denied.catch(() => {})
  play.mockReturnValueOnce(denied)
  await render()
  const timers = vi.getTimerCount()
  await click('Play narration')
  expect(play).toHaveBeenCalledOnce()
  expect(document.querySelector('[title="Play narration"]')).not.toBeNull()
  expect(mediaSession.playbackState).toBe('none')
  expect(vi.getTimerCount()).toBe(timers)
  expect(alert).toHaveBeenCalledOnce()
})

it('only indicates playback after confirmation and reflects an external pause', async () => {
  let start!: () => void
  play.mockReturnValueOnce(new Promise<void>(resolve => { start = resolve }))
  await render()
  await click('Play narration')
  expect(mediaSession.playbackState).toBe('none')
  await act(async () => start())
  expect(document.querySelector('[title="Pause narration"]')).not.toBeNull()
  await act(async () => { mediaActions.get('pause')!() })
  expect(document.querySelector('[title="Play narration"]')).not.toBeNull()
  expect(mediaSession.playbackState).toBe('none')
})

it.each(['Share paper', 'Share journal', 'Copy link'])('reports rejected clipboard writes for %s', async title => {
  writeText.mockRejectedValueOnce(new Error('Clipboard denied'))
  await render(title !== 'Share paper')
  await click(title)
  expect(writeText).toHaveBeenCalledOnce()
  expect(alert).toHaveBeenCalledOnce()
  expect(document.body.textContent).not.toContain('Copied!')
})

it('leaves a cancelled native share alone', async () => {
  Object.assign(navigator, { share: vi.fn().mockRejectedValue(new DOMException('Cancelled', 'AbortError')) })
  await render(true)
  await click('Share journal')
  expect(alert).not.toHaveBeenCalled()
  expect(writeText).not.toHaveBeenCalled()
  expect(document.body.textContent).not.toContain('Copied!')
})

it.each(['Share journal', 'Copy link'])('clears the previous %s confirmation on a failed retry', async title => {
  writeText.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('Clipboard denied'))
  await render(true)
  await click(title)
  expect(document.body.textContent).toContain('Copied!')
  await click(title)
  expect(document.body.textContent).not.toContain('Copied!')
})

it('keeps the existing timed success indicator after a confirmed clipboard write', async () => {
  writeText.mockResolvedValueOnce(undefined)
  await render(true)
  await click('Copy link')
  expect(document.body.textContent).toContain('Copied!')
  await act(async () => { await vi.advanceTimersByTimeAsync(1500) })
  expect(document.body.textContent).not.toContain('Copied!')
  expect(alert).not.toHaveBeenCalled()
})
