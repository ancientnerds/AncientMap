import { afterEach, expect, it, vi } from 'vitest'

const page = vi.hoisted(() => ({
  goto: vi.fn(),
  setViewport: vi.fn(),
  waitForSelector: vi.fn(),
  evaluate: vi.fn(),
  screenshot: vi.fn(),
  close: vi.fn(),
}))
const close = vi.hoisted(() => vi.fn())
vi.mock('puppeteer', () => ({
  default: { launch: async () => ({ newPage: async () => page, close }) },
}))
vi.mock('node:fs/promises', () => ({ mkdir: vi.fn(), stat: async () => ({ size: 100 }) }))

afterEach(() => {
  vi.resetModules()
  vi.clearAllMocks()
  vi.unstubAllEnvs()
})

it.each([
  [{ ok: () => false, status: () => 502 }, /news\.html.*502/],
  [null, /news\.html.*no response/],
])('rejects a failed navigation before a poster can be uploaded', async (response, reason) => {
  vi.stubEnv('PREVIEW_BASE_URL', 'https://test.invalid')
  page.goto.mockResolvedValue(response)
  page.screenshot.mockRejectedValueOnce(new Error('capturing an error page'))
  await expect(import('../capture-previews.mjs')).rejects.toThrow(reason)
  expect(page.screenshot).not.toHaveBeenCalled()
  expect(close).toHaveBeenCalledOnce()
})
