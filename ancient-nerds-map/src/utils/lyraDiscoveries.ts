const KEY = 'lyra_discoveries'

function load(): Set<string> | null {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw === null) return new Set()
    const ids: unknown = JSON.parse(raw)
    if (!Array.isArray(ids) || !ids.every(id => typeof id === 'string')) {
      throw new TypeError('Expected an array of site IDs')
    }
    return new Set(ids)
  } catch (error) {
    // Keep an unreadable history intact. JSON errors can include the stored text.
    console.warn('Cannot read Lyra discoveries', error instanceof Error ? error.name : typeof error)
    return null
  }
}

export function addDiscoveries(ids: string[]): { newCount: number; total: number } | null {
  const set = load()
  if (!set) return null
  const before = set.size
  for (const id of ids) {
    if (id) set.add(id)
  }
  if (set.size > before) {
    try {
      localStorage.setItem(KEY, JSON.stringify([...set]))
    } catch (error) {
      console.warn('Cannot save Lyra discoveries', error instanceof Error ? error.name : typeof error)
      return null
    }
  }
  return { newCount: set.size - before, total: set.size }
}

export function getDiscoveryCount(): number | null {
  return load()?.size ?? null
}
