import type { NewsItemData } from '../../types/news'

/** Third-party sources must use a web URL on every story surface. */
export function isWebUrl(url: unknown): url is string {
  return typeof url === 'string' && (url.startsWith('http://') || url.startsWith('https://'))
}

export function storyVideoUrl(item: NewsItemData): string | undefined {
  const url = item.youtube_deep_url || item.youtube_url
  return isWebUrl(url) ? url : undefined
}
