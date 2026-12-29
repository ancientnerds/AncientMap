/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { NewsItemData } from '../../../types/news'
import ShareButton from '../../ShareButton'
import ArticleBody from '../ArticleBody'
import InlineVideo from '../InlineVideo'

let root: Root
const writeText = vi.fn<(text: string) => Promise<void>>()

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('alert', vi.fn())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  writeText.mockReset().mockResolvedValue(undefined)
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function click(selector: string) {
  await act(async () => document.querySelector<HTMLElement>(selector)!.click())
}

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

const players = () => [...document.querySelectorAll('iframe')].map(f => f.title)

describe('InlineVideo', () => {
  function Player({ name, videoId }: { name: string; videoId: string }) {
    return (
      <InlineVideo videoId={videoId} title={name} watchUrl="" embedClassName="embed">
        {play => <button id={name} onClick={play}>{name}</button>}
      </InlineVideo>
    )
  }

  it.each([['the same video', 'v1'], ['another video', 'v2']])('stops the running player when %s starts', async (_, second) => {
    await act(async () => root.render(<><Player name="a" videoId="v1" /><Player name="b" videoId={second} /></>))
    await click('#a')
    expect(players()).toEqual(['a'])
    await click('#b')
    expect(players()).toEqual(['b'])
    await click('#a')
    expect(players()).toEqual(['a'])
  })
})

describe('ShareButton', () => {
  const copied = () => document.querySelector('button')!.title === 'Link copied'

  beforeEach(async () => {
    await act(async () => root.render(<ShareButton title="Petra" url="https://example.org/petra" className="share" />))
  })

  it('confirms a second copy for its own full time', async () => {
    await click('button')
    await wait(1000)
    await click('button')
    await wait(1499)
    expect(copied()).toBe(true)
    await wait(1)
    expect(copied()).toBe(false)
  })

  it('drops the confirmation of the last copy when the next one fails', async () => {
    writeText.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('Clipboard denied'))
    await click('button')
    expect(copied()).toBe(true)
    await click('button')
    expect(copied()).toBe(false)
    expect(alert).toHaveBeenCalledExactlyOnceWith('Could not copy the link: Clipboard denied')
  })

  it('ignores an earlier copy that ends after a newer one', async () => {
    let finish!: () => void
    writeText.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await click('button')
    await click('button')
    await wait(1500)
    expect(copied()).toBe(false)
    await act(async () => finish())
    expect(copied()).toBe(false)
  })

  it('leaves no timer behind when it goes away', async () => {
    await click('button')
    await act(async () => root.render(null))
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('a journal issue with several stories of one video', () => {
  const FRAME = 'dQw4w9WgXcQ'
  const story = (second: number) => ({
    id: second, headline: `Story at ${second}`, post_text: 'Text.', significance: 5,
    // The frame is taken 2 seconds into the story (SCREENSHOT_OFFSET, screenshot_extractor.py).
    timestamp_seconds: second, screenshot_url: `/data/news/screenshots/${FRAME}_${second + 2}.webp`,
    video: { id: FRAME, title: 'Digs', channel_name: 'Channel', channel_id: 'c' },
  } as unknown as NewsItemData)
  const cite = (key: string) => `<a class="article-citation-link" data-citation="${key}" href="#sources">[${key}]</a>`
  const figure = (second: number) =>
    `<figure class="article-figure"><img src="/data/news/screenshots/${FRAME}_${second}.webp" alt="Frame ${second}"></figure>`

  async function render(html: string) {
    vi.stubGlobal('fetch', async () => Response.json({ V1: story(60), V2: story(300) }))
    await act(async () => root.render(<ArticleBody html={html} articleId={1} />))
  }

  it('starts every frame at the second of its own story', async () => {
    await render(figure(62) + figure(302))
    const links = [...document.querySelectorAll<HTMLAnchorElement>('.article-video-link')].map(a => a.href)
    expect(links.map(href => new URL(href).searchParams.get('t'))).toEqual(['60s', '300s'])
  })

  it('starts a frame without a cited story at the second it shows', async () => {
    await render(figure(600))
    expect(document.querySelector<HTMLAnchorElement>('.article-video-link')!.href).toContain('&t=600s')
  })

  it('does not hand a running player to the next card under the pointer', async () => {
    await render(`<p>${cite('V1')} and ${cite('V2')}</p>`)
    const hover = (key: string) => act(async () => {
      document.querySelector(`a[data-citation="${key}"]`)!.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
    })
    await hover('V1')
    await click('.citation-popover .news-card-thumb')
    expect(players()).toEqual(['Story at 60'])
    await hover('V2')
    expect(document.querySelector('.citation-popover')!.textContent).toContain('Story at 300')
    expect(players()).toEqual([])
  })
})
