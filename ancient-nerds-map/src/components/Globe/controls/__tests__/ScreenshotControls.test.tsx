/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import html2canvas from 'html2canvas'
import { reportAchievementEvent } from '../../../../utils/cardApi'
import { useScreenshot } from '../../../../hooks/globe/useScreenshot'
import { ScreenshotControls } from '../ScreenshotControls'

vi.mock('html2canvas', () => ({ default: vi.fn() }))
vi.mock('../../../../utils/cardApi', () => ({ reportAchievementEvent: vi.fn() }))

const capture = vi.mocked(html2canvas)
const report = vi.mocked(reportAchievementEvent)
const download = vi.fn()
let root: Root
/** What the click handler returns, so that a failed capture can be awaited. */
let clicked: Promise<unknown>

/** The globe hands the real hook to the real button. */
function Hud() {
  const { handleScreenshot } = useScreenshot()
  const buttons = ScreenshotControls({
    // The rejection is observed here as well: only the handler's own answer is under test.
    onScreenshot: () => { const taken = handleScreenshot(); taken.catch(() => {}); return taken },
    onShowHud: () => {},
  })
  const onClick = buttons.props.children[0].props.onClick as () => unknown
  return <button onClick={() => { clicked = Promise.resolve(onClick()) }} />
}

beforeEach(async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(download)
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<Hud />))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  capture.mockReset()
  report.mockReset()
  download.mockReset()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const press = () => act(async () => document.querySelector('button')!.click())

it('records no screenshot when the capture fails', async () => {
  capture.mockRejectedValue(new Error('canvas failed'))
  await press()
  const outcome = clicked.then(() => 'taken', error => (error as Error).message)
  await vi.advanceTimersByTimeAsync(200)
  expect(report).not.toHaveBeenCalled()
  expect(await outcome).toBe('canvas failed')
  expect(download).not.toHaveBeenCalled()
  expect(document.body.classList.contains('screenshot-mode')).toBe(false)
})

it('records the screenshot once the file was handed to the browser', async () => {
  let finish!: (canvas: HTMLCanvasElement) => void
  capture.mockReturnValue(new Promise(resolve => { finish = resolve }))
  await press()
  await vi.advanceTimersByTimeAsync(200)
  expect(capture).toHaveBeenCalledTimes(1)
  expect(report).not.toHaveBeenCalled()

  finish({ toDataURL: () => 'data:image/png;base64,AA==' } as HTMLCanvasElement)
  await clicked
  expect(download).toHaveBeenCalledTimes(1)
  expect(report.mock.calls).toEqual([['screenshot_taken']])
})

it('takes one picture when the button is pressed again before it is ready', async () => {
  let finish!: (canvas: HTMLCanvasElement) => void
  capture.mockReturnValue(new Promise(resolve => { finish = resolve }))
  await press()
  const first = clicked
  await vi.advanceTimersByTimeAsync(50)
  await press()
  await vi.advanceTimersByTimeAsync(200)
  expect(capture).toHaveBeenCalledTimes(1)
  // The solid tooltips belong to the running capture until it ends.
  expect(document.body.classList.contains('screenshot-mode')).toBe(true)
  finish({ toDataURL: () => 'data:image/png;base64,AA==' } as HTMLCanvasElement)
  await Promise.all([first, clicked])
  expect(download).toHaveBeenCalledTimes(1)
  expect(report).toHaveBeenCalledTimes(1)
  expect(document.body.classList.contains('screenshot-mode')).toBe(false)

  await press()
  await vi.advanceTimersByTimeAsync(200)
  expect(capture).toHaveBeenCalledTimes(2)
})
