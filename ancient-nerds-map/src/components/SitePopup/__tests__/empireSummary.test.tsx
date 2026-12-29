/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SitePopup from '../SitePopup'

const popup = vi.hoisted(() => ({ isOffline: false, period: null as string | null }))
vi.mock('../../../contexts/OfflineContext', () => ({ useOffline: () => ({ isOffline: popup.isOffline }) }))
vi.mock('../../../services/imageService', () => ({
  fetchWikipediaImages: async () => [],
  isWikipediaUrl: () => false,
}))
vi.mock('../../EmpireMinimap', () => ({ default: () => null }))
vi.mock('../../../services/seshatService', () => ({
  getSeshatDataForEmpire: () => null, getWikipediaUrl: () => null, getSeshatPolityName: () => popup.period,
}))
vi.mock('../../../services/connectors', async importOriginal => ({
  ...await importOriginal<typeof import('../../../services/connectors')>(),
  contentService: { getContentForEmpireTier: () => new Promise(() => {}) },
}))

const ABSENT = 'No description available'
const FAILED = 'Description unavailable'
const missing = async () => new Response(null, { status: 404 })
const article = (extract: string, type = 'standard') => async () => Response.json({ extract, type })

let root: Root
/** Wikipedia's answer per article title. A title without one has no article. */
let articles: Record<string, () => Promise<Response>>
const text = () => document.querySelector('.empire-overview-content')?.textContent

async function showEmpire(name: string, year = 1) {
  await act(async () => root.render(
    <SitePopup isStandalone empire={{ id: 'example', name, region: 'Europe', color: 0 }} empireYear={year} onClose={() => {}} />,
  ))
}

beforeEach(() => {
  popup.isOffline = false
  popup.period = null
  articles = {}
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const title = url.split('/page/summary/')[1]
    return title === undefined ? Response.json({}) : (articles[decodeURIComponent(title)] ?? missing)()
  }))
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('says that there is no description only when Wikipedia has no article', async () => {
  await showEmpire('Kushan')
  expect(text()).toBe(ABSENT)
})

it.each([
  ['a server error', async () => new Response(null, { status: 503 })],
  ['a rate limit', async () => new Response(null, { status: 429 })],
  ['a network failure', async () => { throw new TypeError('Failed to fetch') }],
])('does not present %s as a missing description', async (_kind, failure) => {
  articles.Kushan = failure
  await showEmpire('Kushan')
  expect(text()).toBe(FAILED)
})

it('reports a failure on the second title as well', async () => {
  articles.Kushan_Empire = async () => new Response(null, { status: 503 })
  await showEmpire('Kushan')
  expect(text()).toBe(FAILED)
})

it('does not pass the general article off as the one of a period that failed to load', async () => {
  popup.period = 'Western Han'
  articles.Western_Han = async () => new Response(null, { status: 503 })
  articles.Han_Empire = article('The whole dynasty.')
  await showEmpire('Han Empire')
  expect(text()).toBe(FAILED)
})

it('still uses the general article for a period without one', async () => {
  popup.period = 'Western Han'
  articles.Han_Empire = article('The whole dynasty.')
  await showEmpire('Han Empire')
  expect(text()).toBe('The whole dynasty.')
})

it('finds the article under the title with "Empire", but not a disambiguation page', async () => {
  articles.Kushan_Empire = article('A realm in Bactria.')
  await showEmpire('Kushan')
  expect(text()).toBe('A realm in Bactria.')
  articles.Twin_Empire = article('Twin Empire may refer to two realms.', 'disambiguation')
  await showEmpire('Twin')
  expect(text()).toBe(ABSENT)
})

it('does not claim a missing description while offline', async () => {
  popup.isOffline = true
  await showEmpire('Kushan')
  expect(text()).toBe(FAILED)
  articles.Kushan = article('A realm in Bactria.')
  popup.isOffline = false
  await showEmpire('Kushan')
  expect(text()).toBe('A realm in Bactria.')
})

it('keeps the loaded description, its link and its picture when the connection drops', async () => {
  const extract = 'A realm in Bactria.'
  const thumbnail = { source: 'https://upload.example/coin.jpg' }
  articles.Kushan = async () => Response.json({
    extract, type: 'standard', thumbnail, content_urls: { desktop: { page: 'https://en.wikipedia.org/wiki/Kushan' } },
  })
  const shown = () => ({
    text: text(),
    link: document.querySelector('.popup-link-item.wikipedia')?.getAttribute('href'),
    hero: document.querySelector('.popup-hero-bg')?.getAttribute('src'),
  })
  await showEmpire('Kushan')
  const loaded = shown()
  expect(loaded).toEqual({ text: extract, link: 'https://en.wikipedia.org/wiki/Kushan', hero: thumbnail.source })
  const sent = vi.mocked(fetch).mock.calls.length
  popup.isOffline = true
  await showEmpire('Kushan')
  expect(shown()).toEqual(loaded)
  popup.isOffline = false
  await showEmpire('Kushan')
  expect(shown()).toEqual(loaded)
  expect(fetch).toHaveBeenCalledTimes(sent)
})

it('does not keep the description of another period while offline', async () => {
  popup.period = 'Western Han'
  articles.Western_Han = article('The first half.')
  await showEmpire('Han Empire')
  expect(text()).toBe('The first half.')
  popup.isOffline = true
  popup.period = 'Eastern Han'
  await showEmpire('Han Empire', 100)
  expect(text()).toBe(FAILED)
})
