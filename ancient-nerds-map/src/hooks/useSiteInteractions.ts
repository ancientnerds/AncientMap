/** Public likes, account interactions and browser-only curated site bookmarks. */
import { useState, useEffect, useRef } from 'react'
import { config } from '../config'
import { getAuthToken } from '../contexts/authToken'
import { handleAchievementResponse } from '../components/AchievementToast'
import { discordSignInUrl } from '../utils/discordSignIn'
import { setLocalBookmark, useBrowserAuthToken, useLocalBookmarks, type LocalBookmark } from './useLocalBookmarks'
import { track } from '../analytics'

const EMPTY = { likeCount: 0, liked: false, bookmarked: false, unavailable: false }
const STATUS_ERROR = { error: true, message: 'Could not load your likes and bookmarks. Reopen this site to try again.' }

function hasLikeStatus(data: { liked?: unknown; like_count?: unknown } | null) {
  return typeof data?.liked === 'boolean' && Number.isFinite(data.like_count)
}

export function useSiteInteractions(siteId: string | undefined, site?: Omit<LocalBookmark, 'id'>) {
  const token = useBrowserAuthToken()
  const saved = useLocalBookmarks()
  const [status, setStatus] = useState(EMPTY)
  const [posting, setPosting] = useState(false)
  const busy = posting || status.unavailable
  const [notice, setNotice] = useState<{ error: boolean; message: string }>()
  const session = useRef<{ like: boolean; bookmark: boolean; posting: boolean }>()
  const endpoint = `${config.api.baseUrl}/interactions/sites/${siteId}`
  const bookmarked = token ? status.bookmarked : saved.some(item => item.id === siteId)

  // A POST returns only the toggled fields. A slower initial status response
  // can still fill in the other fields, but only for the same site and login.
  useEffect(() => {
    setStatus(EMPTY)
    setNotice(undefined)
    setPosting(false)
    if (!siteId) return
    const current = { like: false, bookmark: false, posting: false }
    session.current = current
    const headers: Record<string, string> = {}
    if (token) headers.Authorization = `Bearer ${token}`
    fetch(`${endpoint}/status`, { headers, cache: 'no-store' })
      .then(response => {
        if (!response.ok) throw new Error(`Interaction status: HTTP ${response.status}`)
        return response.json()
      })
      .then(data => {
        if (!hasLikeStatus(data) || typeof data.bookmarked !== 'boolean') {
          throw new Error('Missing interaction status')
        }
        if (current === session.current && token === getAuthToken()) {
          setStatus(previous => ({
            unavailable: false,
            likeCount: current.like ? previous.likeCount : data.like_count,
            liked: current.like ? previous.liked : !!token && data.liked,
            bookmarked: current.bookmark ? previous.bookmarked : !!token && data.bookmarked,
          }))
        }
      })
      .catch(() => {
        // A server toggle could remove an existing bookmark or like.
        // Device bookmarks never depend on the public like count.
        if (token && current === session.current && token === getAuthToken()) {
          setStatus(previous => ({ ...previous, unavailable: true }))
        }
      })
    return () => { session.current = undefined }
  }, [siteId, endpoint, token])

  const toggle = async (action: 'like' | 'bookmark') => {
    if (!siteId || busy || token !== getAuthToken()) return
    if (action === 'bookmark' && !site) return
    if (!token) {
      if (action === 'like') {
        // pi-lens-ignore: no-open-redirect
        window.location.href = discordSignInUrl()
        return
      }
      const ok = setLocalBookmark(siteId, bookmarked ? undefined : site)
      if (ok && !bookmarked) track('local_bookmark_saved')
      setNotice({
        error: !ok,
        message: !ok ? 'Could not change this bookmark. Check browser storage.'
          : bookmarked ? 'Removed from this device.' : 'Saved on this device. Find it in Search.',
      })
      return
    }

    const current = session.current
    if (!current || current.posting) return
    current.posting = true
    setPosting(true)
    setNotice(undefined)
    try {
      const response = await fetch(`${endpoint}/${action}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!response.ok) throw new Error('Interaction rejected')
      const data = await response.json()
      if (current !== session.current || token !== getAuthToken()) return
      if (action === 'like' && hasLikeStatus(data)) {
        current.like = true
        setStatus(previous => ({ ...previous, liked: data.liked, likeCount: data.like_count }))
      } else if (action === 'bookmark' && typeof data.bookmarked === 'boolean') {
        current.bookmark = true
        setStatus(previous => ({ ...previous, bookmarked: data.bookmarked }))
      } else throw new Error('Missing interaction confirmation')
      handleAchievementResponse(data)
    } catch {
      if (current === session.current) {
        setNotice({ error: true, message: `Could not confirm your ${action}. Please try again.` })
      }
    } finally {
      current.posting = false
      if (current === session.current) setPosting(false)
    }
  }

  return {
    likeCount: status.likeCount, liked: status.liked, bookmarked, busy, local: !token,
    notice: notice ?? (status.unavailable ? STATUS_ERROR : undefined),
    toggleLike: () => toggle('like'),
    toggleBookmark: () => toggle('bookmark'),
  }
}
