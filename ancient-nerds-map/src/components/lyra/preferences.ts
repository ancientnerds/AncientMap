/** Optional display choices stay usable for this visit with storage disabled. */
export function readPreference(key: string, initial: boolean): boolean {
  try {
    const value = localStorage.getItem(key)
    return value === 'true' || (value !== 'false' && initial)
  } catch {
    return initial
  }
}

export function savePreference(key: string, value: boolean) {
  try { localStorage.setItem(key, String(value)) } catch { /* The component keeps its state. */ }
}
