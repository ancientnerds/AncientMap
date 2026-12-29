/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { storeAuthToken } from '../../../contexts/authToken'
import type { SiteData } from '../../../data/sites'
import { apiDetailToSiteData } from '../../../utils/siteApi'
import { fetchLocalImages, fetchWikipediaImages } from '../../../services/imageService'
import SitePopup from '../SitePopup'
import type { SitePopupProps } from '../types'

vi.mock('../../../contexts/OfflineContext', () => ({ useOffline: () => ({ isOffline: false }) }))
vi.mock('../../../services/imageService', () => ({
  fetchLocalImages: vi.fn(),
  fetchWikipediaImages: vi.fn(),
  isWikipediaUrl: () => false,
}))
vi.mock('../../../data/webcams', async importOriginal => ({
  ...await importOriginal<typeof import('../../../data/webcams')>(),
  fetchWebcams: async () => [],
}))
vi.mock('../../../hooks/useSiteInteractions', () => ({ useSiteInteractions: () => ({}) }))
vi.mock('../../EmpireMinimap', () => ({ default: () => null }))
vi.mock('../../../services/seshatService', () => ({
  getSeshatDataForEmpire: () => null, getWikipediaUrl: () => null,
  getSeshatPolityName: (_id: string, year: number) => 'Period ' + year,
}))
vi.mock('../../../services/connectors', async importOriginal => ({
  ...await importOriginal<typeof import('../../../services/connectors')>(),
  contentService: {
    getContentForSiteTier: () => new Promise(() => {}),
    getContentForEmpireTier: () => new Promise(() => {}),
  },
}))

const site: SiteData = {
  id: 'primary', title: 'Primary', sourceId: 'ancient_nerds', coordinates: [33.5, 23.2],
  category: 'Temple', location: 'Egypt', period: 'Unknown', description: 'First description',
}
const alternate = {
  id: 'other', name: 'Other', sourceId: 'pleiades', sourceName: 'Pleiades', sourceColor: '#555',
  country: 'Egypt', lon: 33.6, lat: 23.1, description: 'Other description',
}
const empire = { id: 'example', name: 'Example Empire', region: 'Europe', color: 0 }
const photos = ['one', 'two'].map(id => ({
  id, source: 'local' as const, full: '/images/' + id, thumb: '/thumbs/' + id, originalUrl: 'https://example.com/' + id,
}))
const request = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>()
const ask = vi.fn()
let root: Root
let overrides: Record<string, () => Promise<Response>>

function get<T extends HTMLElement = HTMLElement>(selector: string) {
  const element = document.querySelector<T>(selector)
  expect(element, selector).not.toBeNull()
  return element!
}

async function show(props: Partial<SitePopupProps> = {}) {
  await act(async () => root.render(
    <SitePopup isStandalone site={site} onClose={() => {}} onAskLyra={ask} {...props} />,
  ))
}

async function click(selector: string) {
  await act(async () => get(selector).click())
}

async function switchSource() {
  await click('.source-switcher-trigger')
  await click('.source-switcher-item:not(.active)')
}

function change(input: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = input instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  storeAuthToken('test')
  vi.mocked(fetchLocalImages).mockReset().mockResolvedValue(null)
  vi.mocked(fetchWikipediaImages).mockReset().mockResolvedValue([])
  overrides = {}
  request.mockImplementation(async (url, init) => {
    const path = new URL(url, location.origin).pathname.replace(/^\/api/, '')
    if (path in overrides) return overrides[path]()
    if (path === '/auth/me') return Response.json({ is_founder: true })
    if (path.endsWith('/alternates')) return Response.json({ alternates: [alternate] })
    if (path === '/news/feed') return Response.json({ items: [] })
    if (path.startsWith('/library/')) return Response.json([])
    if (init?.method === 'PUT') return Response.json({ success: true })
    return Response.json({})
  })
  vi.stubGlobal('fetch', request)
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  request.mockReset()
  ask.mockReset()
})

it('reserves the page heading and initial expanded gallery for the SEO page', async () => {
  await show()
  expect(get('.popup-title-overlay').tagName).toBe('H2')
  expect(document.querySelector('.popup-gallery-section.expanded')).toBeNull()
  await act(async () => root.render(null))
  await show({ fullPage: true })
  expect(get('.popup-title-overlay').tagName).toBe('H1')
  expect(document.querySelector('.popup-gallery-section.expanded')).not.toBeNull()
})

it('asks Lyra about the record visible in the header', async () => {
  await show()
  await switchSource()
  await click('.hero-ask-lyra')
  expect(ask).toHaveBeenCalledWith('site', alternate.id)
})

it('does not carry an alternate selection over to a different primary record', async () => {
  await show()
  await switchSource()
  await show({ site: { ...site, id: 'new', title: 'New primary' } })
  expect(get('.popup-title-overlay').textContent).toBe('New primary')
})

it.each(['.popup-title-row .title-action-btn', '.gallery-expanded-header .title-action-btn', '.coords-action-btn'])(
  'only acknowledges a clipboard write after it succeeds on %s', async selector => {
    let finish!: () => void
    const writeText = vi.fn(() => new Promise<void>(resolve => { finish = resolve }))
    await show()
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    if (selector.startsWith('.gallery')) await click('.gallery-toggle-btn')
    await click(selector)
    expect(writeText).toHaveBeenCalledOnce()
    expect(get(selector).classList.contains('copied')).toBe(false)
    await act(async () => finish())
    expect(get(selector).classList.contains('copied')).toBe(true)
    vi.stubGlobal('alert', vi.fn())
    writeText.mockRejectedValueOnce(new Error('Denied'))
    await click(selector)
    expect(get(selector).classList.contains('copied')).toBe(false)
    expect(alert).toHaveBeenCalledOnce()
  },
)

it.each([
  ['.hero-share-btn', () => get('.hero-share-btn').classList.contains('active')],
  ['[title="Share Google Maps"], [title="Copied!"]', () => document.querySelector('[title="Copied!"]') !== null],
])('confirms the newest shared link alone on %s and names a refusal', async (button, copied) => {
  const writeText = vi.fn(async () => {})
  await show()
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  vi.stubGlobal('alert', vi.fn())
  vi.useFakeTimers()
  try {
    const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
    await click(button)
    await wait(1500)
    await click(button)
    // The timer of the first copy ends in here.
    await wait(1999)
    expect(copied()).toBe(true)
    await wait(1)
    expect(copied()).toBe(false)
    await click(button)
    writeText.mockRejectedValueOnce(new Error('Denied'))
    await click(button)
    expect(copied()).toBe(false)
    expect(alert).toHaveBeenCalledExactlyOnceWith('Could not copy the link: Denied')
  } finally {
    vi.useRealTimers()
  }
})

it('edits and saves the selected source and keeps the edit on return', async () => {
  const onSiteUpdate = vi.fn()
  await show({ onSiteUpdate })
  await switchSource()
  await click('.admin')
  const name = get<HTMLInputElement>('.popup-admin-edit input')
  expect(name.value).toBe(alternate.name)
  act(() => change(name, 'Renamed'))
  await click('.admin-btn.save')
  expect(request).toHaveBeenCalledWith(expect.stringMatching(/\/sites\/other$/), expect.objectContaining({ method: 'PUT' }))
  expect(onSiteUpdate).toHaveBeenCalledWith(alternate.id, expect.objectContaining({ title: 'Renamed' }))
  await switchSource()
  expect(get('.popup-title-overlay').textContent).toBe(site.title)
  await switchSource()
  expect(get('.popup-title-overlay').textContent).toBe('Renamed')
})

it('prevents a draft from being submitted under a different record', async () => {
  await show()
  await click('.admin')
  await switchSource()
  expect(document.querySelector('.popup-admin-edit')).toBeNull()
  expect(get('.popup-description').textContent).toBe(alternate.description)
})

it('ignores a late response from the previous source', async () => {
  let finish!: (r: Response) => void
  overrides['/sites/primary'] = () => new Promise(resolve => { finish = resolve })
  const ref = (domain: string) => ({ url: 'https://' + domain, domain, title: domain, kind: 'article' })
  overrides['/sites/other'] = async () => Response.json({ referenceLinks: [ref('new.example')] })
  await show()
  await switchSource()
  await act(async () => finish(Response.json({ referenceLinks: [ref('old.example')] })))
  expect(get('.ref-link').getAttribute('href')).toBe('https://new.example')
})

it('keeps an empty admin coordinate empty, but permits an explicit zero', async () => {
  await show()
  await click('.admin')
  const lat = get<HTMLInputElement>('.popup-admin-edit input[type="number"]')
  act(() => change(lat, ''))
  expect(lat.value).toBe('')
  expect(get<HTMLButtonElement>('.admin-btn.save').disabled).toBe(true)
  act(() => change(lat, '0'))
  expect(get<HTMLButtonElement>('.admin-btn.save').disabled).toBe(false)
  await click('.admin-btn.save')
  const put = request.mock.calls.find(([, options]) => options?.method === 'PUT')
  expect(JSON.parse(String(put?.[1]?.body)).coordinates).toEqual([site.coordinates[0], 0])
})

it('closes founder editing when the browser signs out', async () => {
  await show()
  await click('.admin')
  await act(async () => storeAuthToken(null))
  expect(document.querySelector('.popup-admin-edit')).toBeNull()
  expect(document.querySelector('.admin')).toBeNull()
})

it('does not present an empire as a point at zero longitude and latitude', async () => {
  await show({ site: undefined, empire, empireYear: 1 })
  expect(document.querySelector('.popup-coords-inline')).toBeNull()
  expect(request.mock.calls.some(([url]) => url.includes('/news/feed') || url.includes('/library/by-site'))).toBe(false)
})

it.each([NaN, 91])('does not embed, share or save a site with invalid latitude %s', async lat => {
  await show({ site: { ...site, coordinates: [0, lat] } })
  expect(document.querySelector('iframe[title="Satellite map"]')).toBeNull()
  expect(document.querySelector('[title="Open in Google Maps"]')).toBeNull()
  expect(document.querySelector('.popup-coords-inline')).toBeNull()
  await click('.admin')
  expect(get<HTMLButtonElement>('.admin-btn.save').disabled).toBe(true)
})

it('keeps site image writes out of empire galleries', async () => {
  vi.mocked(fetchWikipediaImages).mockResolvedValue(photos)
  await show({ site: undefined, empire, empireYear: 1 })
  await click('.gallery-item')
  expect(document.querySelector('.lightbox-set-hero')).toBeNull()
  expect(document.querySelector('.lightbox-remove-image')).toBeNull()
})

it('uses the original URL and removes an excluded photo from the gallery, hero and lightbox', async () => {
  const onSiteUpdate = vi.fn()
  vi.stubGlobal('confirm', vi.fn(() => true))
  vi.mocked(fetchLocalImages)
    .mockResolvedValueOnce({ images: photos, excluded: [] })
    .mockResolvedValue({ images: photos.slice(1), excluded: [photos[0].originalUrl] })
  overrides['/wiki-images/primary/remove-image'] = async () => Response.json({ success: true })
  await show({ site: { ...site, image: photos[0].full }, onSiteUpdate })
  await click('.gallery-item')
  await click('.lightbox-remove-image')
  const write = request.mock.calls.find(([url]) => url.endsWith('/remove-image'))
  expect(JSON.parse(String(write?.[1]?.body)).image_url).toBe(photos[0].originalUrl)
  expect(document.querySelectorAll('.gallery-item')).toHaveLength(1)
  expect(get('.lightbox-image').getAttribute('src')).toBe(photos[1].full)
  expect(document.querySelector('img[src="/images/one"]')).toBeNull()
  expect(onSiteUpdate).toHaveBeenCalledWith(site.id, expect.objectContaining({ image: undefined }))
})

it('does not confirm a hero write without the new path', async () => {
  vi.mocked(fetchLocalImages).mockResolvedValue({ images: photos, excluded: [] })
  overrides['/wiki-images/primary/set-hero'] = async () => Response.json({})
  await show()
  await click('.gallery-item')
  await click('.lightbox-set-hero')
  expect(get('.lightbox-set-hero').textContent).toBe('Failed')
})

it('keeps a late hero confirmation off the next photo', async () => {
  let finish!: (r: Response) => void
  vi.mocked(fetchLocalImages).mockResolvedValue({ images: photos, excluded: [] })
  overrides['/wiki-images/primary/set-hero'] = () => new Promise(resolve => { finish = resolve })
  await show()
  await click('.gallery-item')
  await click('.lightbox-set-hero')
  await click('.lightbox-next')
  await act(async () => finish(Response.json({ success: true, path: '/images/new' })))
  expect(get('.lightbox-image').getAttribute('src')).toBe(photos[1].full)
  expect(get('.lightbox-set-hero').textContent).toBe('Set as Hero')
})

it('does not carry an old empire description over to a period without one', async () => {
  overrides['/rest_v1/page/summary/Period_1'] = async () => Response.json({ extract: 'Old period.' })
  await show({ site: undefined, empire, empireYear: 1 })
  expect(get('.empire-wiki-description').textContent).toBe('Old period.')
  await show({ site: undefined, empire, empireYear: 2 })
  expect(document.querySelector('.empire-wiki-description')).toBeNull()
})

it('does not put a transient alternates failure into the empty-result cache', async () => {
  const sample = { ...site, id: 'failure' }
  overrides['/sites/failure/alternates'] = async () => new Response(null, { status: 503 })
  await show({ site: sample })
  await act(async () => root.render(null))
  delete overrides['/sites/failure/alternates']
  await show({ site: sample })
  expect(document.querySelector('.source-switcher-trigger')).not.toBeNull()
})

it('refreshes alternate records on reopen after an edit', async () => {
  const sample = { ...site, id: 'reopen' }
  await show({ site: sample })
  await act(async () => root.render(null))
  overrides['/sites/reopen/alternates'] = async () => Response.json({ alternates: [{ ...alternate, name: 'Updated' }] })
  await show({ site: sample })
  await switchSource()
  expect(get('.popup-title-overlay').textContent).toBe('Updated')
})

it.each(['First descriptions [1].', 'Replacement'])(
  'shows after saving the description "%s" what opening the site again shows', async description => {
    // What the server answers after the edit: it keeps the citations that the text names and
    // the source article, and names no disclosure for a text that its provenance does not hash.
    const cited = description.includes('[1]')
    const citations = [{ n: 1, title: 'Source', domain: 'cited.example', url: 'https://cited.example/' }]
    const served = {
      id: site.id, name: site.title, sourceId: site.sourceId, lon: 33.5, lat: 23.2,
      type: site.category, country: site.location, description,
      descriptionCitations: cited ? citations : undefined,
      bestWikiUrl: 'https://de.wikipedia.org/wiki/Primary', sourceLanguage: 'de',
    }
    const shown = () => get('.popup-body').innerHTML
    await show({
      fullPage: true,
      site: {
        ...apiDetailToSiteData({ ...served, description: 'First description [1].', descriptionCitations: citations }),
        descriptionAi: 'selected',
        descriptionAttribution: {
          title: 'Primary', url: 'https://en.wikipedia.org/wiki/Primary', licence: 'CC BY-SA 4.0',
          licenceUrl: 'https://creativecommons.org/licenses/by-sa/4.0/', changes: 'shortened', revisionDate: '2026-09-01',
        },
      },
    })
    expect(document.querySelector('[data-description-attribution]')).not.toBeNull()
    await click('.admin')
    act(() => change(get<HTMLTextAreaElement>('.popup-admin-edit textarea'), description))
    await click('.admin-btn.save')
    const saved = shown()
    expect(document.querySelector('[data-description-attribution]')).toBeNull()
    await act(async () => root.render(null))
    await show({ fullPage: true, site: apiDetailToSiteData(served) })
    expect(document.querySelector('.cite-source')?.getAttribute('href')).toBe(cited ? 'https://cited.example/' : undefined)
    expect(saved).toBe(shown())
  },
)
