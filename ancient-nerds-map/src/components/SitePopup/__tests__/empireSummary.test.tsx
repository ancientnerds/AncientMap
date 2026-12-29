/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SitePopup from '../SitePopup'

const popup = vi.hoisted(() => ({ isOffline: false, period: null as string | null }))
vi.mock('../../../contexts/OfflineContext', () => ({ useOffline: () => ({ isOffline: popup.isOffline }) }))
vi.mock('../../../services/imageService', () => ({
  fetchSiteImages: async () => ({ wikipedia: [], excludedUrls: [], europeana: [] }),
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

async function showEmpire(name: string) {
  await act(async () => root.render(
    <SitePopup isStandalone empire={{ id: 'example', name, region: 'Europe', color: 0 }} empireYear={1} onClose={() => {}} />,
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
})
