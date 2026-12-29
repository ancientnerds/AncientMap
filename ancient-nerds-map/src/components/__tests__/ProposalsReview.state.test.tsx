/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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

function show(radarVersion = 0) {
  return act(async () => root.render(
    <ProposalsReview token="test" isFounder columnCount={1} radarVersion={radarVersion} onViewSite={() => {}} />,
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

it('reloads the queue after a radar decision, but not the case on screen', async () => {
  await show()
  await show(1)
  expect(index).toHaveBeenCalledTimes(2)
  await click('.radar-merge-result')
  await click('.lyra-promote-btn')
  await show(2)
  expect(document.querySelector('.radar-modal')).not.toBeNull()
  expect(proposal).toHaveBeenCalledTimes(1)
  await click('.news-page-chip')
  expect(index).toHaveBeenCalledTimes(3)
})

describe('an answer that arrives after the founder went on', () => {
  const other = { ...entry, id: 'two', name: 'Other proposal' }
  let finish: (response: Response) => Promise<void>

  /** Rejects the first case and leaves it before the API has answered. */
  async function rejectAndLeave() {
    let decided = false
    index.mockImplementation(async () => Response.json({ items: decided ? [other] : [entry, other] }))
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return new Promise<Response>(resolve => {
        finish = response => act(async () => { decided = response.ok; resolve(response) })
      })
      if (url.endsWith('/review-index')) return index()
      return url.endsWith('/two') ? Response.json({ ...detail, ...other }) : proposal()
    }))
    await show()
    await click('.radar-merge-result')
    await click('.radar-dismiss-btn')
    await click('.radar-dismiss-confirm')
    await click('.news-page-chip')
  }
  const queue = () => [...document.querySelectorAll('.radar-merge-result strong')].map(e => e.textContent)

  it.each([
    ['confirmation', () => Response.json({ success: true })],
    ['conflict', () => Response.json({ detail: 'The case changed.' }, { status: 409 })],
  ])('keeps the next case open on a late %s', async (_kind, response) => {
    await rejectAndLeave()
    await act(async () => document.querySelectorAll<HTMLElement>('.radar-merge-result')[1].click())
    await click('.lyra-promote-btn')
    await finish(response())
    expect(document.querySelector('.lyra-discovery-name')?.textContent).toContain('Other proposal')
    expect(document.querySelector('.radar-modal')).not.toBeNull()
  })

  it('takes the decided case off the queue on screen', async () => {
    await rejectAndLeave()
    expect(queue()).toEqual(['Proposal', 'Other proposal'])
    await finish(Response.json({ success: true }))
    expect(queue()).toEqual(['Other proposal'])
  })

  it('names the case that could not be decided', async () => {
    await rejectAndLeave()
    await finish(Response.json({ detail: 'Missing country' }, { status: 422 }))
    expect(document.querySelector('[role="alert"]')?.textContent).toBe('Proposal: Missing country')
  })
})
