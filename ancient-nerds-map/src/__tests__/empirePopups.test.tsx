/**
 * The empire popup, the globe that draws the empire's borders and the chat that links to it share
 * one year. This runs the real App and the real Globe: only WebGL, the minimap's own Mapbox and the
 * network are replaced. Every request stays open until the test answers it.
 *
 * @vitest-environment jsdom
 */
import { act, type ComponentProps } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type FilterPanelType from '../components/FilterPanel'
import type GlobeType from '../components/Globe'
import type { SiteData } from '../data/sites'

type GlobeProps = ComponentProps<typeof GlobeType>
type FilterProps = ComponentProps<typeof FilterPanelType>
const globe = vi.hoisted(() => ({ props: null as unknown }))
const filter = vi.hoisted(() => ({ props: null as unknown }))
vi.mock('three', async original => {
  class WebGLRenderer {
    domElement = document.createElement('canvas')
    debug = {}
    info = { render: {}, memory: {}, programs: [] }
    capabilities = { getMaxAnisotropy: () => 1, maxTextureSize: 4096 }
    getContext() { return { getExtension: () => null, isContextLost: () => false } }
    getPixelRatio() { return 1 }
    render() {} setSize() {} setPixelRatio() {} setClearColor() {} dispose() {} forceContextLoss() {} compile() {} initTexture() {}
  }
  return { ...await original<object>(), WebGLRenderer }
})
vi.mock('../components/Globe', async original => {
  const { default: Globe } = await original<{ default: typeof GlobeType }>()
  return { default: (props: GlobeProps) => { globe.props = props; return <Globe {...props} /> } }
})
vi.mock('../components/EmpireMinimap', () => ({
  default: ({ year }: { year: number }) => <output className="minimap">{year}</output>,
}))
vi.mock('../components/FilterPanel', () => ({ default: (props: unknown) => { filter.props = props; return null } }))
vi.mock('../data/sites', async original => {
  const site = (id: string, coordinates: [number, number]): SiteData => ({
    id, title: id, coordinates, periodStart: -100, period: '500 BC - 1 AD', category: 'City',
    location: 'Italy', description: '', sourceId: 'ancient_nerds',
  })
  return {
    ...await original<object>(),
    fetchSites: async () => [site('within', [18, 43]), site('beyond', [100, 0])],
    getDefaultEnabledSourceIds: () => ['ancient_nerds'],
  }
})
vi.mock('../utils/globeSupport', async original => ({ ...await original<object>(), checkGlobeSupport: () => ({ ok: true }) }))
vi.mock('../utils/deviceTier', async original => ({ ...await original<object>(), isPhoneOrSmallScreen: () => false }))

import App from '../App'
import { AUTH_TOKEN_KEY, _resetAuthTokenForTests } from '../contexts/authToken'

const YEARS = [10, 40, 117]
const metadata = (years = YEARS) => ({ years, defaultYear: years[0], centroids: {} })
const borders = { features: [{ geometry: { type: 'Polygon', coordinates: [[[10, 40], [20, 40], [20, 50], [10, 40]]] } }] }
const file = (empire: string, name: string | number) => `/data/historical/${empire}/${name}${name === 'metadata' ? '.json' : '.geojson'}`

/** Every request for a URL in the order it was sent, with what became of it. */
const requests: { url: string; signal?: AbortSignal; answer: (response: Response) => void }[] = []
const sent = (url: string) => requests.filter(request => request.url === url)
async function answer(url: string, body: unknown, status = 200, request = sent(url).at(-1)) {
  expect(request, `request for ${url}`).toBeDefined()
  await act(async () => {
    request!.answer(typeof body === 'string' ? new Response(body, { status }) : Response.json(body, { status }))
    await new Promise(done => setTimeout(done, 0))
  })
}

const $ = <T extends Element = HTMLElement>(selector: string) => document.querySelector<T>(selector)
const slider = () => $<HTMLInputElement>('.empire-popup-year-slider')!
/** The year in the popup's text and on its map. */
const shown = () => [$('.empire-year-slider-row .empire-year-display')?.textContent, $('.minimap')?.textContent]
/** The year in the globe's Empire Borders window. */
const listed = () => $('.empire-row-inline.active .empire-year-display')?.textContent
const demo = () => (window as unknown as { __DEMO: { showEmpire(id: string): Promise<void>; hideAllEmpires(): void; setEmpireTimeline(on: boolean): void } }).__DEMO
const setValue = (field: HTMLInputElement | HTMLTextAreaElement, value: string) => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value)
  field.dispatchEvent(new Event('input', { bubbles: true }))
}
const settle = (ms = 0) => act(async () => { await new Promise(done => setTimeout(done, ms)) })

/** Switch an empire on, outside the "By Period" timeline, so that its default year is drawn. */
async function draw(empire: string, years = YEARS) {
  await act(async () => demo().setEmpireTimeline(false))
  await act(async () => { void demo().showEmpire(empire) })
  await answer(file(empire, 'metadata'), metadata(years))
  await answer(file(empire, years[0]), borders)
}
/** What a click on the drawn empire does. */
const openPopup = (empire: string, years = YEARS) =>
  act(async () => (globe.props as GlobeProps).onEmpireClick!(empire, years[0], years))

const arrowTo = (index: number) => act(async () => setValue(slider(), String(index)))
async function dragTo(index: number) {
  await act(async () => slider().dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
  await act(async () => setValue(slider(), String(index)))
  await act(async () => slider().dispatchEvent(new MouseEvent('mouseup', { bubbles: true })))
}

async function askLyra(reply: string) {
  await act(async () => (globe.props as GlobeProps).onAIAgentClick!())
  await act(async () => setValue($<HTMLTextAreaElement>('.lyra-chat-input')!, 'Who ruled?'))
  await act(async () => $('.lyra-chat-send-btn')!.click())
  const events = [{ type: 'diffusion', content: reply }, { type: 'done' }]
  await answer(requests.find(request => request.url.endsWith('/lyra/chat'))!.url,
    events.map(event => `data: ${JSON.stringify(event)}\n\n`).join(''))
}
const clickChip = () => act(async () => $('.lyra-empire-chip')!.click())

let root: Root
beforeAll(() => import('../components/LyraChatModal')) // App loads it on demand
beforeEach(async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  // An aborted request ends no sooner than the others, like a read from the offline cache.
  vi.stubGlobal('fetch', (url: string, init?: RequestInit) => new Promise<Response>(resolve => {
    requests.push({ url: String(url), signal: init?.signal ?? undefined, answer: resolve })
  }))
  Element.prototype.scrollIntoView = vi.fn()
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  localStorage.setItem(AUTH_TOKEN_KEY, 'jwt')
  window.history.replaceState(null, '', '/globe.html?demo=1')
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<App />))
  await settle()
})
afterEach(() => {
  act(() => root.unmount())
  document.body.innerHTML = ''
  localStorage.clear()
  _resetAuthTokenForTests()
  requests.length = 0
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('the year chosen in the popup of a drawn empire', () => {
  beforeEach(async () => {
    await draw('roman')
    await openPopup('roman')
    expect(shown()).toEqual(['10 AD', '10'])
  })

  it('stays where the slider was released while the globe loads its borders', async () => {
    await dragTo(1)
    expect(shown()).toEqual(['40 AD', '40'])
    expect(sent(file('roman', 40)).map(request => request.signal!.aborted)).toEqual([false])
    await settle(350) // The thumb glides to the year of the popup.
    expect(slider().value).toBe('1')
    await answer(file('roman', 40), borders)
    expect(shown()).toEqual(['40 AD', '40'])
  })

  it('appears at once for the arrow keys and the period buttons', async () => {
    await arrowTo(1)
    expect(shown()).toEqual(['40 AD', '40'])
    expect(listed()).toBe('40 AD')
    await act(async () => [...document.querySelectorAll<HTMLButtonElement>('.empire-period-segment')]
      .find(button => button.textContent!.includes('Principate'))!.click())
    expect(shown()).toEqual(['117 AD', '117'])
  })

  it('gives way to the drawn year when its borders fail', async () => {
    await arrowTo(1)
    await answer(file('roman', 40), {}, 503)
    expect(shown()).toEqual(['10 AD', '10'])
    expect(listed()).toBe('10 AD')
  })

  it('can return to the drawn year and be chosen again', async () => {
    await arrowTo(1)
    await arrowTo(0)
    expect(shown()).toEqual(['10 AD', '10'])
    await arrowTo(1)
    expect(sent(file('roman', 40)).map(request => request.signal!.aborted)).toEqual([true, false])
    await answer(file('roman', 40), borders)
    expect(shown()).toEqual(['40 AD', '40'])
  })

  it('does not move the filter within empires before the borders are there', async () => {
    const sites = () => (globe.props as GlobeProps).sites.map(site => site.id)
    expect(sites()).toEqual(['within', 'beyond'])
    await act(async () => (filter.props as FilterProps).onSearchWithinEmpiresChange!(true))
    expect(sites()).toEqual(['within'])
    await arrowTo(1)
    expect(sites()).toEqual(['within'])
    await answer(file('roman', 40), { features: [{ geometry: { type: 'Polygon', coordinates: [[[90, -10], [110, -10], [110, 10], [90, 10], [90, -10]]] } }] })
    expect(sites()).toEqual(['beyond'])
  })

  it('does not draw an empire that was switched off meanwhile', async () => {
    await act(async () => demo().hideAllEmpires())
    await arrowTo(1)
    expect(shown()).toEqual(['40 AD', '40'])
    expect(sent(file('roman', 40))).toEqual([])
  })
})

describe('an empire linked in a chat answer', () => {
  const egypt = [-2276, -2226, -1651, -1076, -325]
  const title = () => $('.popup-title-overlay')?.textContent

  it('opens at the linked period although the globe never loaded the empire', async () => {
    await askLyra('The [Old Kingdom](empire:eg_old_kingdom) grew.')
    await clickChip()
    expect($('.lyra-chat-input')).not.toBeNull()
    await answer(file('egyptian', 'metadata'), metadata(egypt))
    expect(shown()).toEqual(['2226 BC', '-2226'])
    expect($('.empire-period-segment.active')?.textContent).toContain('Old Kingdom')
    expect($('.lyra-chat-input')).toBeNull()
    expect(sent(file('egyptian', -2226))).toEqual([]) // Not switched on: the globe draws nothing.
  })

  it('moves the globe and an open popup to the linked period', async () => {
    await draw('egyptian', egypt)
    await openPopup('egyptian', egypt)
    await askLyra('The [New Kingdom](empire:eg_new_kingdom) grew.')
    await clickChip()
    await answer(file('egyptian', 'metadata'), metadata(egypt))
    expect(shown()).toEqual(['1076 BC', '-1076'])
    await answer(file('egyptian', -1076), borders)
    expect(shown()).toEqual(['1076 BC', '-1076'])
  })

  it('keeps the linked period while the globe is still loading the empire for the first time', async () => {
    await act(async () => { void demo().showEmpire('egyptian') })
    await askLyra('The [Old Kingdom](empire:eg_old_kingdom) grew.')
    await clickChip()
    const [ofGlobe, ofPopup] = sent(file('egyptian', 'metadata'))
    await answer(ofPopup.url, metadata(egypt), 200, ofPopup)
    await answer(ofGlobe.url, metadata(egypt), 200, ofGlobe)
    await answer(file('egyptian', -2226), borders)
    expect(shown()).toEqual(['2226 BC', '-2226'])
  })

  it('names a period without borders instead of showing the borders of another one', async () => {
    const elam = [-2151, -1226]
    await draw('elam', elam)
    await askLyra('The [Proto-Elamites](empire:ir_elam_proto) traded.')
    await clickChip()
    await answer(file('elam', 'metadata'), metadata(elam))
    expect(title()).toContain('Proto-Elamite')
    expect(shown()).toEqual(['2700 BC', '-2700'])
    expect(sent(file('elam', -2700))).toEqual([])
  })

  it('opens at the default year when the link names the whole empire', async () => {
    await askLyra('The [Parthians](empire:ir_parthian_empire) rode.')
    await clickChip()
    await answer(file('parthian', 'metadata'), { ...metadata([-202, 162, 230]), defaultYear: 162 })
    expect(shown()).toEqual(['162 AD', '162'])
  })
})
