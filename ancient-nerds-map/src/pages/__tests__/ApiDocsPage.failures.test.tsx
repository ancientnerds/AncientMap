// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { CopyButton } from '../../components/metadata/CopyButton'
import ApiDocsPage from '../ApiDocsPage'

vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))

const writeText = vi.fn<(text: string) => Promise<void>>()
let host: HTMLDivElement
let root: Root
beforeEach(async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  vi.stubGlobal('alert', vi.fn())
  vi.stubGlobal('fetch', async (url: string) => url.endsWith('/openapi.json')
    ? Response.json({ paths: {} }) : new Response(null, { status: 503 }))
  host = document.createElement('div')
  root = createRoot(host)
  await act(async () => root.render(<><ApiDocsPage /><CopyButton text="metadata" /></>))
})
afterEach(() => {
  act(() => root.unmount())
  vi.unstubAllGlobals()
  writeText.mockReset()
})

const copyBoth = () => act(async () => {
  host.querySelector<HTMLElement>('.api-base-url')!.click()
  host.querySelector<HTMLElement>('.meta-copy-btn')!.click()
})

it('keeps API docs visible when the facet list cannot load and explains the missing data', () => {
  expect(host.querySelector('.api-base-url')).toBeTruthy()
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/facet.*503/i)
})

it('only confirms clipboard writes once the browser accepts them', async () => {
  let release!: () => void
  writeText.mockReturnValue(new Promise<void>(resolve => { release = resolve }))
  await copyBoth()
  expect.soft(host.querySelector('.api-copy-hint')?.textContent).toBe('Copy')
  expect.soft(host.querySelector('.meta-copy-btn.copied')).toBeNull()
  await act(async () => release())
  expect(host.querySelector('.api-copy-hint')?.textContent).toBe('Copied!')
  expect(host.querySelector('.meta-copy-btn.copied')).not.toBeNull()
})

it('displays a rejection without leaving either button in the copied state', async () => {
  writeText.mockResolvedValueOnce(undefined).mockResolvedValueOnce(undefined)
  await copyBoth()
  writeText.mockRejectedValue(new Error('Permission denied'))
  await copyBoth()
  expect(alert).toHaveBeenCalledTimes(2)
  expect(alert).toHaveBeenCalledWith(expect.stringContaining('Permission denied'))
  expect(host.querySelector('.api-copy-hint')?.textContent).toBe('Copy')
  expect(host.querySelector('.meta-copy-btn.copied')).toBeNull()
})

it('gives a second copy its own full confirmation time', async () => {
  vi.useFakeTimers()
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  try {
    writeText.mockResolvedValue(undefined)
    await copyBoth()
    await wait(1400)
    await copyBoth()
    // The timers of the first copy end in here.
    await wait(1400)
    expect.soft(host.querySelector('.api-copy-hint')?.textContent).toBe('Copied!')
    expect.soft(host.querySelector('.meta-copy-btn.copied')).not.toBeNull()
    await wait(600)
    expect(host.querySelector('.api-copy-hint')?.textContent).toBe('Copy')
    expect(host.querySelector('.meta-copy-btn.copied')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})
