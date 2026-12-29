import { runInNewContext } from 'node:vm'
import type { Page } from 'puppeteer'
import { afterEach, expect, it, vi } from 'vitest'

import { StreamRecorder } from '../capture'
import { settle } from '../helpers'

const write = vi.hoisted(() => vi.fn())
vi.mock('fs', () => ({ writeFileSync: write }))

// Execute the recorder's own page-side loop with a synthetic canvas and clock.
function take(mapboxTilesLoaded: () => boolean) {
  const requestFrame = vi.fn()
  const window = {
    __DEMO: { mapboxTilesLoaded },
    __captureStream: { getVideoTracks: () => [{ requestFrame }] },
    __tickFrame: vi.fn(),
    __logProgress: vi.fn(),
  }
  const page = {
    evaluate: (code: string) => runInNewContext(code, {
      window, setTimeout, clearTimeout, requestAnimationFrame: (draw: () => void) => draw(),
    }),
  } as unknown as Page
  const recorder = new StreamRecorder({ fps: 1, waitForTiles: true })
  vi.spyOn(recorder, 'start').mockResolvedValue()
  return { requestFrame, result: recorder.capture(page, 1) }
}

afterEach(() => {
  vi.useRealTimers()
  write.mockReset()
})

it('fails the take instead of sampling incomplete Mapbox tiles after 10 seconds', async () => {
  vi.useFakeTimers()
  const { requestFrame, result } = take(() => false)
  await Promise.all([
    expect(result).rejects.toThrow(/Mapbox tiles did not load within 10 s/),
    vi.advanceTimersByTimeAsync(10_001),
  ])
  expect(requestFrame).not.toHaveBeenCalled()
})

it('samples a frame if its tiles arrive on the final poll', async () => {
  vi.useFakeTimers()
  const start = Date.now()
  const { requestFrame, result } = take(() => Date.now() - start >= 10_000)
  await vi.advanceTimersByTimeAsync(10_001)
  await result
  expect(requestFrame).toHaveBeenCalledOnce()
})

it('fails a stalled draw during Mapbox setup at the same deadline as a studio frame', async () => {
  vi.useFakeTimers()
  const page = {
    evaluate: (code: string) => runInNewContext(code, { setTimeout, clearTimeout, requestAnimationFrame: vi.fn() }),
  } as unknown as Page
  const deadline = new Promise(resolve => setTimeout(() => resolve('still waiting'), 30_001))
  await Promise.all([
    expect(Promise.race([settle(page), deadline])).rejects.toThrow(/no animation frame for 30 s/),
    vi.advanceTimersByTimeAsync(30_001),
  ])
})

// onstop can arrive before a FileReader and the async page binding have finished.
async function finish(chunks: string[]) {
  const recorder = new StreamRecorder({})
  const window = {
    __saveVideoChunk: async (base64: string) => {
      await new Promise(resolve => setTimeout(resolve, 250))
      if (base64 === Buffer.from('error').toString('base64')) throw new Error('transfer failed')
      recorder.pushChunk(base64)
    },
  }
  const page = {
    evaluate: (code: string) => runInNewContext(code, {
      window, setTimeout, console,
      document: { querySelector: () => ({ captureStream: vi.fn() }) },
      MediaRecorder: class {
        ondataavailable!: (event: unknown) => void
        onstop!: () => void
        start() {}
        stop() {
          for (const data of chunks) this.ondataavailable({ data: { size: 1, data } })
          this.onstop()
        }
      },
      FileReader: class {
        result = ''
        onloadend!: () => void
        readAsDataURL(blob: { data: string }) {
          this.result = 'data:video/webm;base64,' + Buffer.from(blob.data).toString('base64')
          setTimeout(() => this.onloadend(), blob.data === 'a' ? 2000 : 1)
        }
      },
    }),
  } as unknown as Page
  await recorder.start(page)
  await recorder.stop(page, 'take.webm')
}

it('waits for all WebM chunks in capture order before writing the take', async () => {
  vi.useFakeTimers()
  await Promise.all([finish(['a', 'b']), vi.advanceTimersByTimeAsync(5000)])
  expect(write).toHaveBeenCalledExactlyOnceWith('take.webm', Buffer.from('ab'))
})

it('rejects a take with no WebM data', async () => {
  vi.useFakeTimers()
  await Promise.all([expect(finish([])).rejects.toThrow(/no WebM/i), vi.advanceTimersByTimeAsync(5000)])
  expect(write).not.toHaveBeenCalled()
})

it('propagates a failed transfer before writing a partial WebM', async () => {
  vi.useFakeTimers()
  await Promise.all([expect(finish(['a', 'error'])).rejects.toThrow('transfer failed'), vi.advanceTimersByTimeAsync(5000)])
  expect(write).not.toHaveBeenCalled()
})
