// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import RadarGuestCard from '../RadarGuestCard'
import type { RadarSummary } from '../radarIndex'

const item = {
  id: '00000000-0000-0000-0000-000000000022',
  display_name: 'Temple of the Sun', original_name: 'Temple', aliases: ['Inti'],
  country: 'Peru', site_type: 'Temple', period_name: 'Late Horizon', period_start: 1450, period_end: 1532,
  lat: -13.1, lon: -72.3, location_conflict: false, is_speculative: false, speculative_tag: null,
  source: 'lyra', event_kind: 'new_place' as const, site_id: null, enrichment_status: 'enriched',
  source_count: 2, unique_channels: 1, unique_videos: 2, mention_count: 3, top_news_category: 'excavation',
  enrichment_score: 85, avg_significance: 7, confidence: 'high', data_sources: ['wikidata', 'db_match'],
  thumbnail_url: 'https://images.example/site.jpg', screenshot_url: '/api/news/screenshots/frame.webp',
  description: 'Stone walls', wikipedia_url: 'https://en.wikipedia.org/wiki/Temple', wikidata_id: 'Q42',
  first_seen: '2026-01-03T00:00:00Z', last_mentioned: '2026-01-04T00:00:00Z', updated_at: '2026-01-04T00:00:00Z',
}

let host: HTMLDivElement
let root: Root
const open = vi.fn()
const get = (selector: string) => host.querySelector<HTMLElement>(selector)
function render(patch: Partial<RadarSummary> & Record<string, unknown> = {}) {
  const row = { ...item, ...patch }
  act(() => root.render(<RadarGuestCard row={row} selected onSelect={open} priority />))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn())
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  expect(fetch).not.toHaveBeenCalled()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it('restores the original card, metadata, source chips and real image fallback with no detail requests', () => {
  render()
  expect(get('.lyra-discovery-card .lyra-discovery-name')?.textContent).toContain(item.display_name)
  expect(get('.lyra-db-badge')?.textContent).toBe('RAD')
  expect(get('.lyra-discovery-country-row:has(.lyra-discovery-coords)')?.textContent).toContain('Peru')
  expect(get('[title="Copy site name"]')).toBeTruthy()
  expect(get('[title="Copy coordinates"]')).toBeTruthy()
  expect(get('.lyra-discovery-description')?.textContent).toBe(item.description)
  expect(get('.lyra-discovery-percentage')?.textContent).toBe('85%')
  expect(get('.lyra-status-pill')?.textContent).toBe('Enriched')
  expect(get('.lyra-score-sources .lyra-source-tag')?.textContent).toBe('W')
  expect(get('.lyra-wiki-link')?.getAttribute('href')).toBe(item.wikipedia_url)
  expect(host.textContent).toContain('New place')
  expect(host.textContent).toContain('3 Jan 2026')
  const photo = get('.lyra-discovery-image')!
  expect(photo.getAttribute('src')).toBe(item.thumbnail_url)
  expect(photo.getAttribute('loading')).toBe('eager')
  act(() => photo.dispatchEvent(new Event('error')))
  expect(photo.getAttribute('src')).toContain(item.screenshot_url)
  expect(get('button button, button a, a button, [data-radar-id]')).toBeNull()
  act(() => get('[aria-expanded=false]')!.click())
  expect(get('.lyra-discovery-sources')?.textContent).toContain('Wikidata')
  expect(open).not.toHaveBeenCalled()
  const details = get('button[data-radar-open]')!
  expect(details.getAttribute('aria-pressed')).toBe('true')
  expect(details.textContent).toContain('2 videos')
  act(() => details.click())
  expect(open).toHaveBeenCalledWith(item.id)
  act(() => photo.click())
  expect(open).toHaveBeenCalledTimes(2)
})

it('withholds disputed coordinates and founder content even if data is accidentally present', () => {
  render({
    location_conflict: true, is_speculative: true, speculative_tag: null, review_version: 'secret',
    submission_source: 'https://private.example', ai_reasoning: 'private analysis',
    reviewed_sources: [{ kind: 'register', origin_id: 'private register' }],
    nearby_an_site: { name: 'private location', distance_km: 1 },
  })
  expect(host.textContent).toContain('Location disputed')
  expect(host.textContent).toContain('Speculative')
  expect(get('.lyra-discovery-coords, [title="Copy coordinates"], .radar-review-actions, form')).toBeNull()
  expect(host.innerHTML).not.toMatch(/secret|private|Approve|Reject|Merge/)
})

it('shows existing original sites, missing data and new evidence without invented scores or unsafe URLs', () => {
  render({
    source: 'ancient_nerds', event_kind: 'new_evidence', enrichment_status: 'promoted', site_id: item.id,
    lat: null, thumbnail_url: null, screenshot_url: null, data_sources: undefined, enrichment_score: null,
    wikipedia_url: 'javascript:alert(1)', wikidata_id: null,
  })
  expect(get('.lyra-db-badge')?.textContent).toBe('AN')
  expect(host.textContent).toContain('New evidence')
  expect(host.textContent).toContain('4 Jan 2026')
  expect(host.textContent).toContain('No coordinates')
  expect(get('.lyra-discovery-percentage, .lyra-discovery-image, .lyra-wiki-link')).toBeNull()
  expect(get('[data-radar-open]')).toBeTruthy()
})

it.each([{ source: 'user' }, { enrichment_status: 'rejected' }, { enrichment_status: 'dismissed' }])(
  'never renders nonpublic records %j', patch => {
    render(patch)
    expect(host.innerHTML).toBe('')
  },
)
