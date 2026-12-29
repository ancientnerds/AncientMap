// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import CardsPage from '../CardsPage'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: {}, token: 'test' }) }))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/AchievementToast', () => ({ default: () => null, handleAchievementResponse: vi.fn() }))
vi.mock('../../components/cards/CollectionBrowser', () => ({ default: () => null }))
vi.mock('../../components/cards/CardTile', () => ({ CardTile: () => null }))

const request = vi.fn<typeof fetch>()
const stats = { total_cards: 0, wins: 0, losses: 0, xp: 0, daily_streak: 0, has_claimed_starter: false }
const failure = () => Response.json({ detail: 'Service unavailable' }, { status: 503 })
let host: HTMLDivElement
let root: Root
const click = async (selector: string) => {
  await act(async () => host.querySelector<HTMLButtonElement>(selector)!.click())
}
const render = () => act(async () => root.render(<CardsPage />))

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', request)
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  vi.unstubAllGlobals()
  request.mockReset()
})

it('distinguishes a failed player query from actual zero counts', async () => {
  request.mockResolvedValueOnce(failure())
  await render()
  expect(host.textContent).not.toContain('Cards: 0')
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/stats/i)
  expect(host.querySelector('.starter-btn')).toBeNull()
})

it.each([[2, /decks/i], [3, /leaderboard/i], [4, /packs/i]] as const)(
  'distinguishes a failed tab query from an empty collection in tab %s', async (index, label) => {
    request.mockResolvedValueOnce(Response.json(stats)).mockResolvedValueOnce(failure())
    await render()
    await click('.cards-tab:nth-child(' + index + ')')
    expect(host.querySelector('.cards-empty')).toBeNull()
    expect(host.querySelector('[role=alert]')?.textContent).toMatch(label)
  },
)

it('shows rejected starter and deck activation requests', async () => {
  request.mockResolvedValueOnce(Response.json(stats)).mockResolvedValueOnce(failure())
    .mockResolvedValueOnce(Response.json({ decks: [{ id: 'a', name: 'Deck', is_active: false, card_ids: [] }] }))
    .mockResolvedValueOnce(failure())
  await render()
  expect(host.textContent).toContain('Cards: 0')
  await click('.starter-btn')
  expect.soft(host.querySelector('[role=alert]')?.textContent).toContain('Service unavailable')
  await click('.cards-tab:nth-child(2)')
  await click('.deck-activate-btn')
  expect(host.querySelector('.cards-section [role=alert]')?.textContent).toContain('Service unavailable')
})

it('ignores a stale leaderboard response after sorting again', async () => {
  let release!: (response: Response) => void
  request.mockResolvedValueOnce(Response.json(stats))
    .mockReturnValueOnce(new Promise<Response>(resolve => { release = resolve }))
    .mockResolvedValueOnce(Response.json({ leaderboard: [] }))
  await render()
  await click('.cards-tab:nth-child(3)')
  const sort = host.querySelector('select')!
  await act(async () => {
    sort.value = 'power'
    sort.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await act(async () => release(Response.json({ leaderboard: [{ username: 'stale' }] })))
  expect(host.textContent).toContain('No players yet')
  expect(host.textContent).not.toContain('stale')
})
