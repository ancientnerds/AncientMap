import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { addDiscoveries, getDiscoveryCount } from '../lyraDiscoveries'

const getItem = vi.fn<Storage['getItem']>()
const setItem = vi.fn<Storage['setItem']>()

beforeEach(() => {
  vi.stubGlobal('localStorage', { getItem, setItem })
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  getItem.mockReset()
  setItem.mockReset()
})

it('distinguishes a new browser from an inaccessible discovery history', () => {
  getItem.mockReturnValue(null)
  expect(getDiscoveryCount()).toBe(0)
  expect(addDiscoveries(['a', 'a'])).toEqual({ newCount: 1, total: 1 })
  expect(setItem).toHaveBeenCalledWith('lyra_discoveries', '["a"]')
  expect(console.warn).not.toHaveBeenCalled()
})

it.each(['{invalid', '"invalid"', '{"a":1}', '["a",7]', ''])(
  'does not overwrite damaged history (%s) with the latest message', raw => {
    getItem.mockReturnValue(raw)
    expect.soft(getDiscoveryCount()).toBeNull()
    expect.soft(addDiscoveries(['b'])).toBeNull()
    expect(setItem).not.toHaveBeenCalled()
    expect(console.warn).toHaveBeenCalled()
  },
)

it('does not replace existing entries after access is denied', () => {
  getItem.mockImplementation(() => { throw new Error('Access denied') })
  expect.soft(getDiscoveryCount()).toBeNull()
  expect.soft(addDiscoveries(['new'])).toBeNull()
  expect(setItem).not.toHaveBeenCalled()
  expect(console.warn).toHaveBeenCalled()
})

it('does not interrupt delivery of a chat message or claim new discoveries on quota failure', () => {
  getItem.mockReturnValue('["old"]')
  setItem.mockImplementation(() => { throw new Error('Quota exceeded') })
  expect(addDiscoveries(['old', 'new'])).toBeNull()
  expect(console.warn).toHaveBeenCalled()
})
