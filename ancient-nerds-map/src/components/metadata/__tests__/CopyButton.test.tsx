// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { CopyButton } from '../CopyButton'

const copyText = vi.hoisted(() => vi.fn<(text: string) => Promise<boolean>>())
vi.mock('../../../utils/copyText', () => ({ copyText }))

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('gives a second copy its own full confirmation time', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  copyText.mockResolvedValue(true)
  const host = document.createElement('div')
  const root = createRoot(host)
  await act(async () => root.render(<CopyButton text="29.9792, 31.1342" />))
  const button = host.querySelector('button')!
  const confirmed = () => button.classList.contains('copied')
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

  await act(async () => button.click())
  await wait(1000)
  await act(async () => button.click())
  await wait(1000)
  expect(confirmed()).toBe(true)
  await wait(500)
  expect(confirmed()).toBe(false)
  expect(copyText).toHaveBeenLastCalledWith('29.9792, 31.1342')
  act(() => root.unmount())
})
