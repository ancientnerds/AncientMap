/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { track } from '../../analytics'
import { storyHrefFor } from '../../components/news/NewsCard'
import { RouteProvider } from '../../seo/RouteContext'
import type { StoryRoute } from '../../types/anRoute'
import type { NewsItemData } from '../../types/news'
import StoryPage from '../StoryPage'

vi.mock('../../analytics', async importOriginal => ({
  ...await importOriginal<typeof import('../../analytics')>(), track: vi.fn(),
}))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/news/StoryArticle', () => ({ default: () => null }))

afterEach(() => { vi.unstubAllGlobals() })

it('counts a read story under the key of its cards', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const story = { type: 'story', id: 8395, headline: 'Howard Vyse’s 1837 excavation', related: [] } as unknown as StoryRoute
  const root = createRoot(document.createElement('div'))
  await act(async () => root.render(<RouteProvider value={story}><StoryPage /></RouteProvider>))
  await act(async () => root.unmount())
  // The dashboard groups story_open by this text and links the ones that are a path (TopContent.tsx).
  const card = storyHrefFor({ ...story, post_text: 'Text.', significance: 5 } as unknown as NewsItemData)
  expect(card).toMatch(/^\/news-archive\/.+-8395$/)
  expect(track).toHaveBeenCalledExactlyOnceWith('story_open', { story: card, method: 'landing', context: 'story' })
})
