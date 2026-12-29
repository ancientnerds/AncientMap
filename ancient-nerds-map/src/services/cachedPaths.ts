/**
 * The path and query of every file stored in a cache. One read answers whether many files
 * are there, which the offline download checks ask on every poll (OfflineContext, 5 s).
 */
export async function cachedPaths(cache: Cache): Promise<Set<string>> {
  return new Set((await cache.keys()).map(request => {
    const { pathname, search } = new URL(request.url)
    return pathname + search
  }))
}
