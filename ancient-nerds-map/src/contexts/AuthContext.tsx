/**
 * AuthContext — Discord OAuth authentication state.
 *
 * Stores JWT in localStorage. On mount, validates token via /api/auth/me.
 * Provides user profile, credits, and login/logout actions.
 *
 * The stored token itself lives in ./authToken: that module also announces
 * every change in this tab, which is how a mounted LyraChatModal notices the
 * post-OAuth cookie being promoted (see the comment there).
 */

import { createContext, useContext, useState, useEffect, useReducer, useCallback, type ReactNode } from 'react'
import { config } from '../config'
import {
  AUTH_TOKEN_KEY, clearAuthToken, getAuthToken, getHandoffToken,
  isAuthRejection, storeAuthToken, subscribeAuthToken,
} from './authToken'
import { reportLyraLoginSuccess } from '../analytics/loginFunnel'

export interface AuthUser {
  id: string
  discord_id: string
  username: string
  avatar_url: string | null
  roles: string[]
  credits: number
  is_unlimited: boolean
  is_og_nerd: boolean
  is_founder: boolean
  tier: string
  next_grant_date: string | null
  created_at: string | null
}

interface AuthContextValue {
  user: AuthUser | null
  token: string | null
  isLoggedIn: boolean
  isLoading: boolean
  login: (token: string) => void
  logout: () => void
  refreshCredits: () => Promise<void>
  updateCredits: (credits: number) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

type Session =
  | { status: 'checking'; token: string | null; user: null }
  | { status: 'signedOut'; token: null; user: null }
  | { status: 'unconfirmed'; token: string; user: null }
  | { status: 'authenticated'; token: string; user: AuthUser }

const signedOut: Session = { status: 'signedOut', token: null, user: null }

async function validateToken(token: string, signal: AbortSignal): Promise<Session> {
  // A deploy (503) or network failure is no verdict on the token. Keep it
  // unconfirmed for the next mount, without carrying over the previous user.
  const unconfirmed: Session = { status: 'unconfirmed', token, user: null }
  try {
    const resp = await fetch(`${config.api.baseUrl}/auth/me`, {
      headers: { 'Authorization': `Bearer ${token}` },
      signal,
    })
    if (isAuthRejection(resp.status)) return signedOut
    if (!resp.ok || signal.aborted) return unconfirmed
    return { status: 'authenticated', token, user: await resp.json() }
  } catch {
    return unconfirmed
  }
}

function watchSession(publish: (session: Session) => void, resetChildren: () => void) {
  let check: AbortController | undefined
  let stored: string | null
  // Whose data the mounted children may hold: nobody's (null), a confirmed account's,
  // or unknown (undefined) once they had a token that /auth/me did not judge.
  let holder: AuthUser['id'] | null | undefined = null

  // A write in another tab can precede its storage event. Compare with
  // what was persisted at the start, even if storage refused our write.
  function syncStorage() {
    const current = getAuthToken()
    if (current === stored) return false
    select(current)
    return true
  }

  function select(token: string | null, handoff = false) {
    check?.abort()
    stored = getAuthToken()
    if (!token) return publish(signedOut)

    const previous = holder
    holder = undefined
    check = new AbortController()
    const { signal } = check
    publish({ status: 'checking', token, user: null })
    void validateToken(token, signal).then(session => {
      if (signal.aborted) return
      if (session.status === 'signedOut') holder = previous // a rejected token fetched nothing
      if (syncStorage()) return
      if (session.status === 'authenticated') {
        // Give another account a fresh tree. The same account signing in again
        // keeps the page, with whatever is typed and not saved yet.
        if (previous !== null && previous !== session.user.id) resetChildren()
        holder = session.user.id
      }
      publish(session)
      if (session.status === 'signedOut') clearAuthToken(token)
      if (handoff) reportLyraLoginSuccess(session.status === 'authenticated')
    })
  }

  // Leave the 120 s handoff for other tabs until logout or explicit rejection.
  // Already mounted Lyra gates hear this write before the provider subscribes.
  const cookie = getHandoffToken()
  if (cookie) storeAuthToken(cookie)
  select(cookie ?? getAuthToken(), !!cookie)
  const unsubscribe = subscribeAuthToken(select)
  function onStorage(event: StorageEvent) {
    if (event.key === AUTH_TOKEN_KEY || event.key === null) syncStorage()
  }
  window.addEventListener('storage', onStorage)
  return () => {
    check?.abort()
    unsubscribe()
    window.removeEventListener('storage', onStorage)
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  // Server and hydrating browser both start checking, without reading storage.
  const [session, setSession] = useState<Session>({ status: 'checking', token: null, user: null })
  const [generation, resetChildren] = useReducer((n: number) => n + 1, 0)
  useEffect(() => watchSession(setSession, resetChildren), [])
  const { user, token } = session

  const logout = useCallback(() => {
    if (token) clearAuthToken(token)
  }, [token])

  const setBalance = useCallback((balance: { credits: number; is_unlimited?: boolean }) => {
    setSession(prev => prev.status === 'authenticated' && prev.token === token
      ? { ...prev, user: { ...prev.user, ...balance } }
      : prev)
  }, [token])

  const refreshCredits = useCallback(async () => {
    if (!token) return
    try {
      const resp = await fetch(`${config.api.baseUrl}/auth/credits`, {
        headers: { 'Authorization': `Bearer ${token}` },
      })
      if (resp.ok) {
        const data = await resp.json()
        setBalance({ credits: data.credits, is_unlimited: data.is_unlimited })
      }
    } catch {
      // Ignore — non-critical
    }
  }, [token, setBalance])

  const updateCredits = useCallback((credits: number) => {
    setBalance({ credits })
  }, [setBalance])

  return (
    <AuthContext.Provider
      key={generation}
      value={{
        user,
        token,
        isLoggedIn: session.status === 'authenticated',
        isLoading: session.status === 'checking',
        login: storeAuthToken,
        logout,
        refreshCredits,
        updateCredits,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
