/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import CollectionBrowser from '../CollectionBrowser'
import DeckBuilder from '../DeckBuilder'

vi.mock('../../../config', () => ({ config: { api: { baseUrl: '/api' } } }))
vi.mock('../GameCard', () => ({ GameCard: ({ onRemove, action }: { onRemove?: () => void; action?: React.ReactNode }) =>
  onRemove ? <button className="remove" onClick={onRemove} /> : action }))

let host: HTMLDivElement
let root: Root
const cards = ['1', '2', '3'].map(site_id => ({ site_id, name: site_id }))
const decks = vi.fn<() => Promise<Response>>()
const collection = vi.fn<() => Promise<Response>>()
const synergies = vi.fn<() => Promise<Response>>()

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.endsWith('/decks')) return decks()
    if (url.includes('/collection?')) return collection()
    if (url.endsWith('/deck-synergies')) return synergies()
    throw new Error(url)
  })
  decks.mockReset().mockImplementation(async () => Response.json({ decks: [] }))
  collection.mockReset().mockImplementation(async () => Response.json({ cards, total: cards.length, pages: 1 }))
  synergies.mockReset()
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function click(selector: string, index = 0) {
  await act(async () => host.querySelectorAll<HTMLButtonElement>(selector)[index].click())
}

async function startPreview() {
  await act(async () => root.render(<DeckBuilder token="test" />))
  await click('.card-pick-btn')
  await click('.card-pick-btn', 1)
  await act(async () => { vi.advanceTimersByTime(500) })
}

it('does not re-enable editing through New Deck when the deck list failed to load', async () => {
  decks.mockResolvedValueOnce(new Response(null, { status: 503 }))
  await act(async () => root.render(<DeckBuilder token="test" />))
  await act(async () => host.querySelector<HTMLButtonElement>('.deck-selector-new')?.click())
  expect(host.querySelector<HTMLButtonElement>('.deck-selector-new:enabled')).toBeNull()
  expect(host.querySelector('.deck-error')?.textContent).toMatch(/load decks/)
})

it('does not show a stale synergy after changing the cards of the same deck', async () => {
  let release!: () => void
  synergies.mockImplementationOnce(async () => {
    await new Promise<void>(resolve => { release = resolve })
    return Response.json({ synergies: [{ label: 'Outdated', count: 2, bonus: '+1' }] })
  })
  await startPreview()
  await click('.remove')
  await act(async () => release())
  expect(host.textContent).not.toContain('Outdated')
})

it('reports a failed synergy request while keeping the deck editable', async () => {
  synergies.mockResolvedValueOnce(new Response(null, { status: 500 }))
  await startPreview()
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/synerg/i)
  expect(host.querySelector('.save:enabled')).not.toBeNull()
})

it('does not report zero cards or the previous query count on a failed search', async () => {
  await act(async () => root.render(<CollectionBrowser token="test" />))
  expect(host.querySelector('.cards-count')?.textContent).toBe('3 cards')
  collection.mockResolvedValueOnce(new Response(null, { status: 503 }))
  const field = host.querySelector('input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, 'other')
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(host.querySelector('[role=alert]')).not.toBeNull()
  expect(host.textContent).not.toMatch(/\d+ cards/)
})
