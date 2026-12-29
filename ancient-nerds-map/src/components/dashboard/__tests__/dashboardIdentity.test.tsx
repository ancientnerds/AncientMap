/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

import { Attention } from '../Attention'
import { target } from '../FeedbackInbox'
import { ServerLoad } from '../ServerLoad'
import type { FeedbackItem, Problem, ServerData, ServerReport } from '../types'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

/** StoryArticle sends the story's id and, for a matched story, the site's id. Umami
 *  stores the number with four decimals (event_data.string_value "8395.0000"). */
const story: FeedbackItem = {
  created_at: '2026-10-10T01:00:00Z',
  url_path: '/news-archive/howard-vyses-1837-excavation-8395',
  prompt: 'story_end', answer: 'no', text: null, country: null, paper: null, journal: null,
  site: 'a1662bc9-f57d-40d0-99d8-0a70a1c617a8',
  story: '8395.0000',
}

it('links a rated story to the story, not to the site it is matched with', () => {
  expect(target(story)).toEqual({
    label: 'Story 8395',
    href: 'https://ancientnerds.com/news-archive/howard-vyses-1837-excavation-8395',
  })
  expect(target({ ...story, site: null }).href).toBe('https://ancientnerds.com/news-archive/howard-vyses-1837-excavation-8395')
  expect(target({ ...story, url_path: null })).toEqual({ label: 'Story 8395' })
})

const none = { data: null, error: null }

it('keeps two referrers of one dead link apart', async () => {
  // SQL_NOT_FOUND groups by path and referrer, so one path can hold two of the top rows.
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
  const dead = (from: string): Problem => ({
    kind: 'broken_link', label: '/sites/gone', score: 8, detail: `4 views into nothing, from ${from}`, at: null, last: null,
  })
  const root = createRoot(document.createElement('div'))
  await act(async () => root.render(
    <Attention problems={{ data: { problems: [dead('google.com'), dead('direct')] }, error: null }}
      globe={none} content={none} search={none} vitals={none} server={none} />,
  ))
  await act(async () => root.unmount())
  expect(errors.mock.calls.map(call => String(call[0]))).not.toContainEqual(expect.stringContaining('same key'))
})

const REPORT: ServerReport = {
  now: { t: '2026-10-09T21:05:00+00:00', cpu: 3, load5: 0.3, mem_used: 31, mem_total_mb: 11960, cores: 6, disk_used: 59, disk_free_gb: 79 },
  days: [{ day: '2026-10-09', cpu_avg: 4, cpu_peak: 36, load_peak: 2, mem_peak: 37, disk_used: 59, visitors: 195 }],
  levels: { disk: 'ok', memory: 'ok', cpu: 'ok' },
  silent: true,
  limits: { disk: [80, 90], memory: [85, 95], cpu: [80, 95] },
}
const panel = (report: ServerReport) => {
  const data: ServerData = { report, log_reason: null }
  return renderToString(<ServerLoad state={{ data, error: null }} />).replace(/<!-- -->/g, '')
}

it('dates the peak of a sampler that went quiet instead of calling it today', () => {
  const html = panel(REPORT)
  expect(html).not.toContain('peak today')
  expect(html).toContain('peak 09 Oct 36 %')
  expect(html).toContain('peak 09 Oct 37 %')
  expect(panel({ ...REPORT, silent: false })).toContain('peak today 36 %')
})
