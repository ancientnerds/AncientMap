/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ConnectorStatus } from '../ConnectorStatus'

let root: Root

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

// The tiers are separate requests: one provider can answer for photos and fail for books.
function render(itemsBySource: Record<string, number>, isLoading: boolean) {
  act(() => root.render(
    <ConnectorStatus sourcesSearched={['nara', 'sketchfab']} sourcesFailed={['nara']}
      itemsBySource={itemsBySource} searchTimeMs={5} isLoading={isLoading} />,
  ))
}

it('counts a provider once when it answered one tier and failed another', () => {
  render({ nara: 2, sketchfab: 1 }, true)
  expect(document.querySelector('.connector-status-summary')?.textContent).toBe('Searching 2 sources...')
})

it.each([
  [2, ['With Results: Nara, Sketchfab', 'Failed: Nara']],
  [0, ['With Results: Sketchfab', 'Failed: Nara']],
])('does not report "no results" for a provider that failed (%i items)', (count, sections) => {
  render({ nara: count, sketchfab: 1 }, false)
  act(() => document.querySelector<HTMLButtonElement>('.connector-status-header')!.click())
  expect([...document.querySelectorAll('.connector-status-section')].map(section => {
    const title = section.querySelector('.connector-status-section-title')!.textContent
    const names = [...section.querySelectorAll('.connector-status-name')].map(name => name.textContent)
    return `${title}: ${names.join(', ')}`
  })).toEqual(sections)
})
