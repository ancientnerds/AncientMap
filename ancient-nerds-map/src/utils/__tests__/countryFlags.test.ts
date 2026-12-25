import { describe, expect, it } from 'vitest'
import { getCountryCode, getCountryContinent, getCountryDisplayName, getCountryFlatFlagUrl } from '../countryFlags'

describe('countryFlags: the names of owner decision D170', () => {
  it.each([
    ['Syria (Golan Heights)', 'SY', 'Middle East'],
    ['Palestine', 'PS', 'Middle East'],
    ['Kosovo', 'XK', 'Europe'],
  ])('%s has a flag and a continent', (name, code, continent) => {
    expect(getCountryCode(name)).toBe(code)
    expect(getCountryFlatFlagUrl(name)).toBe(`/flags-flat/${code.toLowerCase()}.webp`)
    expect(getCountryContinent(name)).toBe(continent)
  })

  it('still calls the code SY "Syria"', () => {
    expect(getCountryDisplayName('SY')).toBe('Syria')
  })
})
