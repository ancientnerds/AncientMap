/**
 * The audit panel of a journal page has three outcomes per dimension. A report stored before
 * the third one existed holds booleans only and keeps its markup to the byte.
 */

import { renderToStaticMarkup, renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { JournalQualityReport } from '../../../types/anRoute'
import JournalQualityReportPanel from '../JournalQualityReport'

const REPORT: JournalQualityReport = {
  assessment_score: 1,
  assessment_iterations: 1,
  assessment_dimensions: {},
  fixes_applied: [],
  research_clusters: {},
  total_sources: 21,
  total_elapsed_seconds: 0,
}

/** The chips as the server sends them, for a report as the API's JSON delivers it. */
function chips(dimensions: string): string {
  const report = { ...REPORT, assessment_dimensions: JSON.parse(dimensions) }
  const html = renderToString(<JournalQualityReportPanel report={report} />)
  return html.slice(html.indexOf('</h4>') + '</h4>'.length, html.indexOf('</div></div></details>'))
}

describe('JournalQualityReportPanel', () => {
  it('renders a stored report of booleans as before', () => {
    expect(chips('{"D5_source_quality": true, "D2_citation_coverage": false}')).toBe(
      '<span class="articles-quality-dim pass">✓<!-- --> <!-- -->source quality</span>' +
        '<span class="articles-quality-dim fail">✗<!-- --> <!-- -->citation coverage</span>',
    )
  })

  it('says "not checked" instead of a mark for a dimension without a verdict', () => {
    const html = chips('{"D7_citation_format": true, "D6_spelling": null}')
    const text = html.replace(/<!-- -->/g, '')
    expect(text).toContain('<span class="articles-quality-dim">spelling: not checked</span>')
    expect(text).toContain('✓ citation format')
    expect(text.match(/[✓✗]/g)).toEqual(['✓'])
  })

  it('claims no perfect audit while a dimension is not checked', () => {
    const report = {
      ...REPORT,
      assessment_score: 9,
      assessment_dimensions: { D1_proper_nouns: null },
    }
    const html = renderToStaticMarkup(<JournalQualityReportPanel report={report} />)
    expect(html).toContain('Quality Audit — 9/10</summary>')
  })
})
