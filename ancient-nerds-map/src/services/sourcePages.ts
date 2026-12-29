import { config } from '../config'
import { SITE_PAGE_LIMIT, siteRows, type ApiSite } from '../data/compactSites'

interface SourcePageOptions {
  request: (url: string) => Promise<Response>
  cacheBuster?: string
  yieldToBrowser?: () => Promise<void>
  errorPrefix?: string
}

/**
 * /sites/all returns a complete pinned snapshot, but only one page of a live
 * source. Its count is the page length. Only publish or store the result after
 * the first short page, which can be empty for an exact multiple of the limit.
 */
export async function fetchSourceSites<T>(
  sourceId: string,
  convert: (row: ApiSite) => T,
  { request, cacheBuster, yieldToBrowser, errorPrefix = '' }: SourcePageOptions,
): Promise<T[]> {
  const base = `${config.api.baseUrl}/sites/all?source=${encodeURIComponent(sourceId)}&limit=${SITE_PAGE_LIMIT}`
  const version = cacheBuster ? `&${cacheBuster}` : ''
  const sites: T[] = []
  const seen = new Set<string>()

  for (;;) {
    const skip = sites.length ? `&skip=${sites.length}` : ''
    const response = await request(base + skip + version)
    if (!response.ok) throw new Error(`${errorPrefix}HTTP ${response.status}`)

    await yieldToBrowser?.()
    const data = await response.json()
    const page = siteRows(data, `${errorPrefix}the answer has no sites`)
    await yieldToBrowser?.()

    if (data.dataSource !== 'postgres') {
      if (sites.length) throw new Error(`${errorPrefix}source changed during pagination`)
      return page.map(convert)
    }
    const lastPage = page.length < SITE_PAGE_LIMIT
    if (!sites.length && lastPage) return page.map(convert)

    // Convert each page before requesting another. Retain the IDs to catch a
    // repeated or overlapping page without holding a second copy of the rows.
    for (const row of page) {
      if (seen.has(row.id)) throw new Error(`${errorPrefix}repeated site in paginated source`)
      seen.add(row.id)
      sites.push(convert(row))
    }
    if (lastPage) return sites
  }
}
