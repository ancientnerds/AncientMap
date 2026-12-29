// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'

import { ImageCache } from '../ImageCache'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('releases temporary blob URLs after a bulk download without obscuring a failed image', async () => {
  const revokeObjectURL = vi.fn()
  vi.stubGlobal('URL', { revokeObjectURL })
  vi.spyOn(ImageCache, 'has').mockResolvedValue(false)
  vi.spyOn(ImageCache, 'cacheFromUrl').mockResolvedValueOnce('blob:downloaded').mockResolvedValueOnce(null)
  expect(await ImageCache.bulkCache(['downloaded', 'missing'])).toBe(1)
  expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:downloaded')
})
