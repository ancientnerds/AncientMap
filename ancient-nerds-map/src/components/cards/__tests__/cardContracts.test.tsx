/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { STAR_LEVELS } from '../../../constants/cards'
import DeckBuilder from '../DeckBuilder'
import { StarDisplay } from '../GameCard'

vi.mock('../../../config', () => ({ config: { api: { baseUrl: '/api' } } }))

/** What describe_synergies() in api/cardgame/synergies.py returns for five real groups. */
const SYNERGIES = [
  'Category: 3x Religious → +1 Mystery',
  'Ancient Anchor: 2 pre-empire sites → +1 Mystery to anchors',
  'Temporal: 3x Classical → +1 Legacy',
]
const cards = ['1', '2'].map(site_id => ({ site_id, name: site_id, rarity_tier: 1, total_power: 5 }))

let host: HTMLDivElement
let root: Root

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.endsWith('/decks')) return Response.json({ decks: [] })
    if (url.includes('/collection?')) return Response.json({ cards, total: 2, pages: 1 })
    if (url.endsWith('/deck-synergies')) return Response.json({ synergies: SYNERGIES, bonuses: {} })
    throw new Error(url)
  })
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('shows the synergy sentences the API sends', async () => {
  await act(async () => root.render(<DeckBuilder token="test" />))
  for (const i of [0, 1]) {
    await act(async () => host.querySelectorAll<HTMLButtonElement>('.card-pick-btn')[i].click())
  }
  await act(async () => { vi.advanceTimersByTime(500) })
  expect([...host.querySelectorAll('.deck-synergy-row')].map(row => row.textContent)).toEqual(SYNERGIES)
})

const stars = (level: number, xp: number) => renderToString(<StarDisplay level={level} xp={xp} />)

it('counts the duplicates of a new card from zero, because it starts at star 1 without any', () => {
  // One duplicate: the second star needs STAR_LEVELS[2] duplicates in total.
  const html = stars(1, 1)
  expect(html).not.toMatch(/-\d/) // "-1/3 to next star" and a bar of width -33 %
  expect(html).toContain(`title="1/${STAR_LEVELS[2]} to next star"`)
  expect(html).toContain('width:20%')
  expect(stars(1, STAR_LEVELS[2] - 1)).toContain(`title="${STAR_LEVELS[2] - 1}/${STAR_LEVELS[2]} to next star"`)
})

it('counts every later star from the threshold the card has passed', () => {
  expect(stars(2, 6)).toContain('title="1/5 to next star"')
  expect(stars(4, 20)).toContain('title="2/13 to next star"')
  expect(stars(5, 40)).not.toContain('to next star')
})
