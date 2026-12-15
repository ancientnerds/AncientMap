/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { track } from '../../analytics'
import SiteComparison from '../SiteComparison'

vi.mock('../../analytics', () => ({ track: vi.fn() }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const site = {
  id: 'one', name: 'Sanghao', lat: 34, lon: 72, country: 'Pakistan', site_type: 'Cave',
  period_name: '< 4500 BC', source_url: 'https://example.org/one',
  comparison: {
    id: 'two', name: 'Spirit Cave', lat: 19, lon: 98, country: 'Thailand', site_type: 'Cave',
    period_name: '< 4500 BC', source_url: 'https://example.org/two',
    path: '/sites/thailand/spirit-cave-two', question: 'What was found in the caves?',
  },
}
afterEach(() => {
  history.replaceState(null, '', '/')
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

it('includes both records and their sources without JavaScript', () => {
  const html = renderToStaticMarkup(<SiteComparison site={site} />)
  expect(html).toContain('What was found')
  expect(html).toContain('https://example.org/one')
  expect(html).toContain('https://example.org/two')
  expect(html).toContain('before 4500 BC')
  expect(html).toContain('km')
  expect(html).not.toContain('NaN')
  expect(renderToStaticMarkup(<SiteComparison site={{ ...site, comparison: undefined }} />)).toBe('')
  expect(renderToStaticMarkup(<SiteComparison site={{ ...site, source_url: 'javascript:alert(1)' }} />)).toBe('')
})

it('restores a comparison link without generating a manual selection or site open', async () => {
  history.replaceState(null, '', '/sites/pakistan/sanghao?private=1#compare-two')
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const container = document.createElement('div')
  const root = createRoot(container)
  try {
    await act(async () => root.render(<SiteComparison site={site} />))
    expect(container.querySelector('details')!.open).toBe(true)
    expect(track).toHaveBeenCalledWith('comparison_available', { site: 'one' })
    expect(track).not.toHaveBeenCalledWith('comparison_follow', expect.anything())
    const link = container.querySelector<HTMLAnchorElement>('a[href^="/sites/"]')!
    link.addEventListener('click', event => event.preventDefault())
    await act(async () => link.click())
    expect(track).toHaveBeenCalledWith('comparison_follow', { site: 'two' })
    await act(async () => container.querySelector('button')!.click())
    expect(writeText).toHaveBeenCalledWith(location.origin + '/sites/pakistan/sanghao#compare-two')
    expect(container.textContent).toContain('Link copied')
    expect(vi.mocked(track).mock.calls.map(([name]) => name)).not.toContain('site_open')
    expect(vi.mocked(track).mock.calls.map(([name]) => name)).not.toContain('comparison_open')
  } finally {
    await act(async () => root.unmount())
  }
})
