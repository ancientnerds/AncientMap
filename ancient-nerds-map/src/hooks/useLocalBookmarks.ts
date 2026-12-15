import { useMemo, useSyncExternalStore } from 'react'
import { getAuthToken, subscribeAuthToken } from '../contexts/authToken'

export interface LocalBookmark {
  id: string
  title: string
  country?: string
}

const KEY = 'an_local_bookmarks'
const UPDATED = 'an-local-bookmarks-changed'
const EMPTY: readonly LocalBookmark[] = []

function subscribe(notify: () => void) {
  const unsubscribe = subscribeAuthToken(notify)
  window.addEventListener('storage', notify)
  window.addEventListener(UPDATED, notify)
  return () => {
    unsubscribe()
    window.removeEventListener('storage', notify)
    window.removeEventListener(UPDATED, notify)
  }
}

export function useBrowserAuthToken() {
  return useSyncExternalStore(subscribe, getAuthToken, () => null)
}

function snapshot() {
  try {
    return getAuthToken() ? null : localStorage.getItem(KEY)
  } catch {
    return null
  }
}

function decode(raw: string | null): LocalBookmark[] {
  const items = raw === null ? [] : JSON.parse(raw)
  if (!Array.isArray(items) || !items.every(item =>
    typeof item?.id === 'string' && typeof item.title === 'string'
    && (item.country === undefined || typeof item.country === 'string')
  )) throw new Error('Invalid bookmark data')
  return items
}

export function useLocalBookmarks(): readonly LocalBookmark[] {
  const raw = useSyncExternalStore(subscribe, snapshot, () => null)
  return useMemo(() => {
    try { return raw ? decode(raw) : EMPTY } catch { return EMPTY }
  }, [raw])
}

// Only public site information is stored. Never import these saves into an account.
export function setLocalBookmark(id: string, site?: Omit<LocalBookmark, 'id'>): boolean {
  if (getAuthToken()) return false
  try {
    const items = decode(localStorage.getItem(KEY)).filter(item => item.id !== id)
    if (site) items.unshift({ id, title: site.title, country: site.country })
    localStorage.setItem(KEY, JSON.stringify(items))
    window.dispatchEvent(new Event(UPDATED))
    return true
  } catch {
    // Leave unreadable records untouched and report storage failures to the caller.
    return false
  }
}
