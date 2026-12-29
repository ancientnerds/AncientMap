import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { formatRelativeDate, timeAgo } from '../../utils/formatters'
import NewsTicker from './NewsTicker'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

function ticker(hours: number, latest: string | null = null) {
  return renderToStaticMarkup(<NewsTicker totalDisplayed={1} stats={{
    total_items: 1, total_videos: 1, total_articles: 0, total_channels: 1,
    total_duration_hours: hours, latest_item_date: latest,
  }} />)
}

it.each([[36, '1d 12h'], [47.9, '2d 0h'], [23.9, '1d 0h'], [12.4, '12h']] as const)(
  'rounds %s hours only once before splitting days and hours', (hours, expected) => {
    expect(ticker(hours)).toContain(expected + ' of footage')
  },
)

it('treats a zoneless database timestamp as UTC and respects supplied offsets', () => {
  vi.stubEnv('TZ', 'America/Los_Angeles')
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-03-15T12:15:00Z'))
  for (const timestamp of ['2026-03-15T11:00:00', '2026-03-15T11:00:00Z', '2026-03-15T13:00:00+02:00']) {
    expect.soft(ticker(4, timestamp)).toContain('latest: 1h ago')
    expect.soft(formatRelativeDate(timestamp)).toBe('1h ago')
    expect.soft(timeAgo(timestamp)).toBe('1h ago')
  }
})
