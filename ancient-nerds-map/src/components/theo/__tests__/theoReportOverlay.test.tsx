/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../../../contexts/AuthContext'
import TheoReportOverlay from '../TheoReportOverlay'

let root: Root
const copy = vi.fn()

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.replaceChildren()
  copy.mockReset()
  vi.unstubAllGlobals()
})

async function open(report: string, props: Partial<Parameters<typeof TheoReportOverlay>[0]> = {}) {
  const result = { report, sites_found: 0, tools_used: 0, total_tokens: 0, duration_ms: 0 }
  await act(async () => root.render(
    <AuthProvider>
      <TheoReportOverlay question="Baalbek" result={result} pipelineTrace={null} durationMs={0}
        sitesFound={0} toolsUsed={0} onClose={vi.fn()} {...props} />
    </AuthProvider>,
  ))
}

const outline = () =>
  [...document.querySelectorAll('.theo-report-body :is(h1, h2, h3, p)')].map(el => [el.tagName, el.textContent])

it('keeps a level-three heading and repairs an inline level-two one', async () => {
  await open('# Trilithon\n\nThe quarry. ## Stones\n\n### The first block\n\nIt lies there.')
  expect(outline()).toEqual([
    ['H1', 'Trilithon'], ['P', 'The quarry.'], ['H2', 'Stones'], ['H3', 'The first block'], ['P', 'It lies there.'],
  ])
})

it.each([['a divider line', 'One.\n\n---\n\nTwo.'], ['a trailing divider', 'One. ---\n\nTwo.'], ['a tight divider', 'One.\n\n---\nTwo.']])(
  'keeps the paragraphs around %s apart', async (_name, report) => {
    await open(report)
    expect(outline()).toEqual([['P', 'One.'], ['P', 'Two.']])
  })

it('keeps the site and video links of a paper alive, and no script link', async () => {
  const links = '[Ur](site:42) [Dig](lyra-video:abc:90) [Talk](youtube:xyz) [Bad](javascript:alert(1))'
  await open(`${links}\n\n## References\n\n[1] ${links}`)
  for (const part of ['.theo-report-body', '.theo-references-body']) {
    const hrefs = [...document.querySelectorAll(`${part} a`)].map(a => [a.textContent, a.getAttribute('href')])
    expect(hrefs, part).toEqual(expect.arrayContaining([
      ['Ur', '/site.html?id=42'],
      ['Dig', 'https://youtube.com/watch?v=abc'],
      ['Talk', 'https://youtube.com/watch?v=xyz'],
      ['Bad', ''],
    ]))
  }
})

it('shortens only citation markers to their number', async () => {
  const references = Array.from({ length: 10 }, (_, i) => `[${i + 1}] Survey ${i + 1} \u2014 https://doi.org/10.1000/${i + 1}`)
  await open(`Cited [10], see [Tomb 5](https://a.example/tomb).\n\n## References\n\n${references.join('\n\n')}`)
  const links = (part: string) =>
    [...document.querySelectorAll(`${part} a`)].map(a => [a.textContent, a.getAttribute('href')])
  expect(links('.theo-report-body')).toEqual([
    ['[10]', 'https://doi.org/10.1000/10'], ['Tomb 5', 'https://a.example/tomb'],
  ])
  expect(links('.theo-references-body')).toEqual(
    references.map((_, i) => Array(2).fill(`https://doi.org/10.1000/${i + 1}`)),
  )
})

it('shares the public page of a public paper', async () => {
  await open('Review', { publicSlug: 'the-trilithon' })
  await act(async () => document.querySelector<HTMLElement>('.theo-report-share')!.click())
  expect(copy).toHaveBeenCalledExactlyOnceWith(`${window.location.origin}/research/the-trilithon`)
})

it('offers no edit that the server refuses for a published paper', async () => {
  await open('Review', { requestId: 'item', isOwner: true, isPublic: true, initialEditing: true })
  expect(document.querySelector('.theo-edit-btn')).toBeNull()
  expect(outline()).toEqual([['P', 'Review']])

  await open('Review', { requestId: 'item', isOwner: true })
  expect(document.querySelector('.theo-edit-btn')).not.toBeNull()
})
