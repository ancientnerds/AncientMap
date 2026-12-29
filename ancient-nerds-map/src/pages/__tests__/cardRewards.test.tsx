/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import AccountPage from '../AccountPage'
import CardsPage from '../CardsPage'

const user = { id: 'u', username: 'User', roles: [], next_grant_date: '2027-01-05T00:00:00+00:00' }
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user, token: 'test', isLoggedIn: true, isLoading: false }) }))
vi.mock('../../config', () => ({ config: { api: { baseUrl: '/api' } } }))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/AchievementToast', () => ({ default: () => null, handleAchievementResponse: vi.fn() }))
vi.mock('../../components/cards/CollectionBrowser', () => ({ default: () => <i>collection</i> }))
vi.mock('../../components/cards/CardTile', () => ({ CardTile: ({ card }: { card: { name: string } }) => <b>{card.name}</b> }))

/** The answers of api/cardgame/rewards.py claim_daily() on a day with each kind of streak reward. */
const daily = { credits: 100, card: { site_id: 'd', name: 'Delphi' } }
const packDay = {
  ...daily, daily_streak: 7,
  streak_reward: {
    type: 'pack', value: 'uncommon', streak: 7,
    cards: ['Petra', 'Tikal', 'Tikal'].map(name => ({ site_id: name, name })),
  },
}
const creditDay = { ...daily, daily_streak: 3, streak_reward: { type: 'credits', value: '150', streak: 3 } }
const plainDay = { ...daily, daily_streak: 1, streak_reward: null }

let host: HTMLDivElement
let root: Root
let routes: Record<string, unknown>
const timeZone = process.env.TZ
const pages = [['CardsPage', <CardsPage />, '.daily-btn', '.starter-btn'], ['AccountPage', <AccountPage />, '.daily', '.starter']] as const

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', async (url: string) => {
    if (!(url in routes)) throw new Error(url)
    return Response.json(routes[url])
  })
  routes = {
    '/api/cards/player-stats': { total_cards: 0, wins: 0, losses: 0, xp: 0, daily_streak: 0, has_claimed_starter: false },
    '/api/auth/credits': { credits: 12, is_unlimited: false, usage: [], grants: [] },
    '/api/interactions/me/likes': [],
    '/api/interactions/me/bookmarks': [],
    '/api/cards/packs': { packs: { common: { cost: 500, cards: 3, guarantees: ['Common', 'Common', 'Common'] } } },
  }
  history.replaceState(null, '', '/account.html#profile')
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  if (timeZone === undefined) delete process.env.TZ
  else process.env.TZ = timeZone
})

async function click(selector: string) {
  await act(async () => host.querySelector<HTMLButtonElement>(selector)!.click())
}

it.each(pages)('%s names the cards of a streak pack, which the claim has already opened', async (_, page, dailyButton) => {
  routes['/api/cards/daily'] = packDay
  await act(async () => root.render(page))
  await click(dailyButton)
  expect(host.textContent).toContain(
    '+100 credits | Card: Delphi | Streak: 7 days | Streak bonus: Uncommon Pack opened: Petra, Tikal, Tikal',
  )
})

it.each(pages)('%s names a credit bonus and stays silent without one', async (_, page, dailyButton) => {
  routes['/api/cards/daily'] = creditDay
  await act(async () => root.render(page))
  await click(dailyButton)
  expect(host.textContent).toContain('Streak: 3 days | Streak bonus: +150 credits')
  routes['/api/cards/daily'] = plainDay
  await click(dailyButton)
  expect(host.textContent).toContain('Streak: 1 days')
  expect(host.textContent).not.toContain('Streak bonus')
})

it.each(pages)('%s says how many starter cards were given', async (_, page, _daily, starterButton) => {
  routes['/api/cards/starter'] = { cards: [], count: 10 }
  await act(async () => root.render(page))
  await click(starterButton)
  if (page.type === AccountPage) await click('.account-tab')
  expect(host.textContent).toContain('Starter deck claimed: 10 cards')
})

it.each(pages)('%s says that no starter card was given', async (_, page, _daily, starterButton) => {
  // claim_starter_deck() draws Common and Uncommon cards the player does not own.
  routes['/api/cards/starter'] = { cards: [], count: 0 }
  await act(async () => root.render(page))
  await click(starterButton)
  expect(host.textContent).toContain('No starter cards available')
  expect(host.textContent).not.toContain('Starter deck claimed')
})

it('lists a card that a pack contains twice under two keys', async () => {
  const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
  routes['/api/cards/pack/open'] = { cards: packDay.streak_reward.cards }
  await act(async () => root.render(<CardsPage />))
  await click('.cards-tab:nth-child(4)')
  await click('.pack-open-btn')
  expect([...host.querySelectorAll('.pack-result b')].map(b => b.textContent)).toEqual(['Petra', 'Tikal', 'Tikal'])
  expect(errors.mock.calls.map(call => String(call[0]))).not.toContainEqual(expect.stringContaining('same key'))
})

it('names the UTC day of the next credit grant in every time zone', async () => {
  process.env.TZ = 'America/Los_Angeles'
  expect(new Date(user.next_grant_date).getDate()).toBe(4) // the time zone is active
  await act(async () => root.render(<AccountPage />))
  const day = new Date(user.next_grant_date).toLocaleDateString(undefined, { timeZone: 'UTC' })
  expect(host.textContent).toContain(`Next grant: ${day}`)
})
