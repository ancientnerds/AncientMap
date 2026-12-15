/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import DeckBuilder from '../DeckBuilder'
import CollectionBrowser from '../CollectionBrowser'
import { reportAchievementEvent } from '../../../utils/cardApi'
import CardsPage from '../../../pages/CardsPage'

vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ user: {}, token: 'test' }) }))
vi.mock('../../layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../AchievementToast', () => ({ default: () => null, handleAchievementResponse: vi.fn() }))

vi.mock('../../../config', () => ({ config: { api: { baseUrl: '/api' } } }))
vi.mock('../GameCard', () => ({ GameCard: ({ card }: { card: { name: string } }) => <i>{card.name}</i> }))
vi.mock('../CardTile', () => ({ CardTile: ({ card }: { card: { name: string } }) => <b>{card.name}</b> }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const cards = Array.from({ length: 201 }, (_, i) => ({ site_id: String(i + 1), name: 'Site ' + (i + 1) }))
let host: HTMLDivElement
let root: Root
let missing: boolean
let claimed: boolean
const request = vi.fn(async (url: string, init?: RequestInit) => {
  const { pathname, searchParams } = new URL(url, 'http://localhost')
  if (pathname === '/api/cards/player-stats') {
    return Response.json({ total_cards: claimed ? 201 : 0, has_claimed_starter: claimed })
  }
  if (pathname === '/api/cards/starter') {
    claimed = true
    return Response.json({})
  }
  if (pathname === '/api/cards/decks') {
    return Response.json({ decks: [{ id: 'existing', name: 'Old', card_ids: ['201', '1'] }] })
  }
  if (pathname === '/api/cards/collection') {
    const ids = searchParams.getAll('site_id')
    const q = searchParams.get('q') || ''
    const available = !claimed ? [] : missing ? cards.slice(0, 200) : cards
    const list = available.filter(c => (!ids.length || ids.includes(c.site_id)) && c.name.includes(q))
    const limit = Number(searchParams.get('per_page'))
    return Response.json({ cards: list.slice(0, limit), total: list.length, pages: Math.ceil(list.length / limit) })
  }
  if (init?.method) return Response.json({})
  throw new Error(url)
})
beforeEach(() => {
  missing = false
  claimed = true
  request.mockClear()
  vi.stubGlobal('fetch', request)
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

it('preserves the full ordered deck even when a card falls beyond page 1', async () => {
  await act(async () => root.render(<DeckBuilder token="test" />))
  expect([...host.querySelectorAll('i')].map(e => e.textContent)).toEqual(['Site 201', 'Site 1'])
  await act(async () => host.querySelector<HTMLButtonElement>('.save')!.click())
  const save = request.mock.calls.find(([, init]) => init?.method === 'PUT')
  expect(JSON.parse(String(save?.[1]?.body)).card_ids).toEqual(['201', '1'])
})

it('does not save a partial deck when a card cannot be loaded', async () => {
  missing = true
  await act(async () => root.render(<DeckBuilder token="test" />))
  expect(host.querySelector<HTMLButtonElement>('.save')?.disabled).toBe(true)
  expect(host.querySelector('.deck-error')?.textContent).toMatch(/load/i)
})

it('freezes editing and slot changes until activation finishes', async () => {
  await act(async () => root.render(<DeckBuilder token="test" />))
  let release!: () => void
  const held = new Promise<void>(resolve => { release = resolve })
  request.mockImplementationOnce(async () => {
    await held
    return Response.json({})
  })
  try {
    await act(async () => host.querySelector<HTMLButtonElement>('.activate')!.click())
    expect(host.querySelector<HTMLButtonElement>('.deck-selector-new')!.disabled).toBe(true)
    expect(host.querySelector<HTMLButtonElement>('.save')!.disabled).toBe(true)
    expect(host.querySelector<HTMLButtonElement>('.delete')!.disabled).toBe(true)
  } finally {
    await act(async () => release())
  }
})

it('ignores a late response from a deck that has been left', async () => {
  let release!: () => void
  const held = new Promise<void>(resolve => { release = resolve })
  const normal = request.getMockImplementation()!
  request.mockImplementation(async (url, init) => {
    if (url.includes('site_id=')) await held
    return normal(url, init)
  })
  try {
    await act(async () => root.render(<DeckBuilder token="test" />))
    await act(async () => host.querySelector<HTMLButtonElement>('.deck-selector-new')!.click())
    await act(async () => release())
    expect(host.querySelector('i')).toBeNull()
    expect(host.querySelector<HTMLButtonElement>('.save')?.disabled).toBe(true)
  } finally {
    request.mockImplementation(normal)
  }
})

it('searches cards beyond the first page', async () => {
  await act(async () => root.render(<CollectionBrowser token="test" />))
  const input = host.querySelector('input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '201')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(host.querySelector('b')?.textContent).toBe('Site 201')
})

it('sends authenticated events to the configured API prefix exactly once', () => {
  reportAchievementEvent('layers_enabled', 'test', { layer_count: 5 })
  expect(request.mock.calls[0][0]).toBe('/api/cards/achievements/event')
  expect(JSON.parse(String(request.mock.calls[0][1]?.body))).toEqual({ event_type: 'layers_enabled', layer_count: 5 })
})

it('reloads a visible empty collection after claiming a starter pack', async () => {
  claimed = false
  await act(async () => root.render(<CardsPage />))
  expect(host.querySelector('.cards-empty')).not.toBeNull()
  await act(async () => host.querySelector<HTMLButtonElement>('.starter-btn')!.click())
  expect(host.querySelector('b')?.textContent).toBe('Site 1')
})
