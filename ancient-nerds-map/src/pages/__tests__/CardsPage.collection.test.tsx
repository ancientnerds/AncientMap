/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import CardsPage from '../CardsPage'

// The collection browser is the real one: a claim must not cost the player the page they are on.
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: {}, token }) }))
vi.mock('../../config', () => ({ config: { api: { baseUrl: '/api' } } }))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/AchievementToast', () => ({ default: () => null, handleAchievementResponse: vi.fn() }))
vi.mock('../../components/cards/CardTile', () => ({ CardTile: ({ card }: { card: { name: string } }) => <b>{card.name}</b> }))

const dailyWithoutCard = { credits: 100, card: null, daily_streak: 2, streak_reward: null }
const dailyWithCard = { ...dailyWithoutCard, card: { site_id: 'd', name: 'Delphi' } }

let token: string
let host: HTMLDivElement
let root: Root
let owned: number
let starterClaimed: boolean
let daily: unknown
let requests: string[]
/** The next answer of the given path waits for `release`. */
let held: { path: string; answer: Promise<Response | null> } | null
let release: (failure?: Response) => void

function hold(path: string) {
  held = { path, answer: new Promise(resolve => { release = failure => resolve(failure ?? null) }) }
}

beforeEach(() => {
  token = 'test'
  owned = 60
  starterClaimed = true
  requests = []
  held = null
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const { pathname } = new URL(url, 'http://localhost')
    requests.push(`${init?.method ?? 'GET'} ${pathname.replace('/api/cards/', '')}`)
    if (held?.path === pathname) {
      const { answer } = held
      held = null
      const failure = await answer
      if (failure) return failure
    }
    switch (pathname) {
      case '/api/cards/player-stats':
        return Response.json({ total_cards: owned, wins: 0, losses: 0, xp: 0, daily_streak: 1, has_claimed_starter: starterClaimed })
      case '/api/cards/collection':
        return Response.json({ cards: [{ site_id: 'p', name: 'Petra' }], total: owned, pages: 2 })
      case '/api/cards/daily':
        if (daily === dailyWithCard) owned++
        return Response.json(daily)
      case '/api/cards/starter':
        starterClaimed = true
        return Response.json({ cards: [], count: 0 })
      case '/api/cards/decks':
        return Response.json({ decks: [{ id: 'a', name: 'Deck', is_active: false, card_ids: [] }] })
      case '/api/cards/decks/a/activate':
        return Response.json({})
    }
    throw new Error(url)
  })
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.unstubAllGlobals()
})

const click = (selector: string) => act(async () => host.querySelector<HTMLButtonElement>(selector)!.click())
const type = (element: HTMLInputElement | HTMLSelectElement, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value')!.set!.call(element, value)
  element.dispatchEvent(new Event(element instanceof HTMLInputElement ? 'input' : 'change', { bubbles: true }))
})
const view = () => ({
  search: host.querySelector<HTMLInputElement>('.collection-search')!.value,
  rarity: host.querySelector<HTMLSelectElement>('.cards-toolbar select')!.value,
  page: host.querySelector('.cards-pagination span')?.textContent,
})
const secondPage = { search: 'pet', rarity: '2', page: 'Page 2 / 2' }

/** Page 2 of a filtered collection, after the requests of the first load. */
async function openSecondPage() {
  await act(async () => root.render(<CardsPage />))
  await type(host.querySelector<HTMLInputElement>('.collection-search')!, 'pet')
  await type(host.querySelector<HTMLSelectElement>('.cards-toolbar select')!, '2')
  await click('.cards-pagination button:last-child')
  expect(view()).toEqual(secondPage)
  requests = []
}

it('keeps the page, the filters and the player bar while the stats reload after a reward without a card', async () => {
  daily = dailyWithoutCard
  await openSecondPage()
  hold('/api/cards/player-stats')
  await click('.daily-btn')
  expect.soft(host.querySelector('.player-bar')?.textContent).toContain('Cards: 60')
  expect.soft(view()).toEqual(secondPage)
  await act(async () => release())
  expect(host.textContent).toContain('+100 credits')
  expect(view()).toEqual(secondPage)
  expect(requests).toEqual(['POST daily', 'GET player-stats'])
})

it('loads the collection once more after a reward with a card', async () => {
  daily = dailyWithCard
  await openSecondPage()
  await click('.daily-btn')
  expect(host.querySelector('.player-bar')?.textContent).toContain('Cards: 61')
  expect(host.querySelector('.cards-count')?.textContent).toBe('61 cards')
  expect(requests).toEqual(['POST daily', 'GET player-stats', 'GET collection'])
})

it('reports stats that fail to reload and keeps the collection in place', async () => {
  daily = dailyWithoutCard
  await openSecondPage()
  hold('/api/cards/player-stats')
  await click('.daily-btn')
  await act(async () => release(Response.json({ detail: 'Service unavailable' }, { status: 503 })))
  expect(host.querySelector('.player-bar [role=alert]')?.textContent).toContain('Service unavailable')
  expect(host.querySelector('.player-bar')?.textContent).not.toContain('Cards:')
  expect(view()).toEqual(secondPage)
  expect(requests).toEqual(['POST daily', 'GET player-stats'])
})

it('does not show the stats of the previous account while those of the next one load', async () => {
  await act(async () => root.render(<CardsPage />))
  expect(host.querySelector('.player-bar')?.textContent).toContain('Cards: 60')
  token = 'next'
  hold('/api/cards/player-stats')
  await act(async () => root.render(<CardsPage />))
  expect(host.querySelector('.player-bar')?.textContent).not.toContain('Cards:')
  await act(async () => release())
  expect(host.querySelector('.player-bar')?.textContent).toContain('Cards: 60')
})

it('does not send a second starter claim while the stats of the first one reload', async () => {
  starterClaimed = false
  await act(async () => root.render(<CardsPage />))
  hold('/api/cards/player-stats')
  await click('.starter-btn')
  await act(async () => host.querySelector<HTMLButtonElement>('.starter-btn')?.click())
  await act(async () => release())
  expect(requests.filter(request => request === 'POST starter')).toHaveLength(1)
  expect(host.querySelector('.starter-btn')).toBeNull()
  expect(host.textContent).toContain('No starter cards available')
})

it('does not offer the previous deck list while the decks reload after an activation', async () => {
  await act(async () => root.render(<CardsPage />))
  await click('.cards-tab:nth-child(2)')
  hold('/api/cards/decks')
  await click('.deck-activate-btn')
  expect(host.querySelector('.deck-activate-btn')).toBeNull()
  await act(async () => release())
  expect(host.querySelector('.deck-card')).not.toBeNull()
})
