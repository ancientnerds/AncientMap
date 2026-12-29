/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ProposalsReview from '../ProposalsReview'

vi.mock('../lyra/useSiteLookup', () => ({ useSiteLookup: () => ({ state: 'ready', sites: [] }) }))

const entry = {
  id: 'one', name: 'Proposal', kind: 'proposal', status: 'needs_decision',
  aliases: [], related: [], ready: false, conflict: false, evidence_count: 1, review_version: 'version',
}
const detail = {
  ...entry, location_rung: 'none', an_site_id: 'curated',
  evidence: [], corpus_kinds: [], missing_core_fields: [],
  dedup_trace: [{ site_id: 'curated', site: 'Nearby site', distance_m: null }],
}
let root: Root
const index = vi.fn<() => Promise<Response>>()
const proposal = vi.fn<() => Promise<Response>>()

function show() {
  return act(async () => root.render(
    <ProposalsReview token="test" isFounder columnCount={1} onViewSite={() => {}} />,
  ))
}

async function click(selector: string) {
  const button = document.querySelector<HTMLButtonElement>(selector)
  expect(button, selector).not.toBeNull()
  await act(async () => button!.click())
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  index.mockImplementation(async () => Response.json({ items: [entry] }))
  proposal.mockImplementation(async () => Response.json(detail))
  vi.stubGlobal('fetch', vi.fn((url: string) => url.endsWith('/review-index') ? index() : proposal()))
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  index.mockReset()
  proposal.mockReset()
})

it('preserves the matching site without reporting a zero distance for an unknown location', async () => {
  await show()
  await click('.radar-merge-result')
  await click('.radar-merge-btn')
  const near = document.querySelector('.radar-merge-nearby')
  expect(near?.textContent).toContain('Nearby site')
  expect(near?.textContent).not.toContain('0 km')
})

it('shows a real zero distance in the duplicate warning', async () => {
  proposal.mockImplementation(async () => Response.json({
    ...detail, dedup_trace: [{ ...detail.dedup_trace[0], distance_m: 0 }],
  }))
  await show()
  await click('.radar-merge-result')
  expect(document.querySelector('.lyra-discovery-nearby-an')?.textContent).toContain('0 km')
})

it('removes earlier cases if the refreshed queue is unavailable', async () => {
  await show()
  await click('.radar-merge-result')
  index.mockImplementation(async () => new Response(null, { status: 503 }))
  await click('.news-page-chip')
  expect(document.querySelector('[role="alert"]')?.textContent).toContain('503')
  expect(document.querySelector('.radar-merge-result')).toBeNull()
})

it('shows a failed detail load when the returned case does not match the selection', async () => {
  proposal.mockImplementation(async () => Response.json({ ...detail, id: 'different' }))
  await show()
  await click('.radar-merge-result')
  expect(document.querySelector('[role="alert"]')).not.toBeNull()
  expect(document.querySelector('.radar-review-actions')).toBeNull()
})
