/** @vitest-environment jsdom */

import { act, StrictMode, useEffect, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { peekLoginPending, setLoginPending } from '../../analytics/loginFunnel'
import { AuthProvider, useAuth } from '../AuthContext'
import { getAuthToken, storeAuthToken } from '../authToken'

// Exercise the cookie and storage key the OAuth callback and other tabs use.
const KEY = 'an_auth_token'
const signedOut = { user: null, token: null, isLoggedIn: false, isLoading: false }
const request = vi.fn<typeof fetch>()
let auth: ReturnType<typeof useAuth>
let initialUser: string | null
let mounts: number
let root: Root

function Probe() {
  auth = useAuth()
  // Like account-specific data in children, this stays mounted across renders.
  const [first, setFirst] = useState<string | null>(null)
  const { user } = auth
  useEffect(() => {
    if (user) setFirst(current => current ?? user.id)
  }, [user])
  useEffect(() => { mounts++ }, [])
  initialUser = first
  return null
}

async function mount(strict = false) {
  const tree = <AuthProvider><Probe /></AuthProvider>
  await act(async () => root.render(strict ? <StrictMode>{tree}</StrictMode> : tree))
}

// Keep fetch pending even after cancellation to exercise results already in flight.
function delayResponse() {
  let release!: (response: Response) => void
  request.mockReturnValueOnce(new Promise<Response>(resolve => { release = resolve }))
  return (response: Response) => act(async () => { release(response) })
}

function replaceInOtherTab(token: string | null) {
  const oldValue = getAuthToken()
  if (token) localStorage.setItem(KEY, token)
  else localStorage.removeItem(KEY)
  act(() => { window.dispatchEvent(new StorageEvent('storage', { key: KEY, oldValue, newValue: token })) })
}

beforeEach(() => {
  mounts = 0
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', request)
  request.mockImplementation(async () => Response.json({ id: 'alice', credits: 10 }))
  root = createRoot(document.createElement('div'))
})

afterEach(() => {
  act(() => root.unmount())
  vi.restoreAllMocks()
  request.mockReset()
  vi.unstubAllGlobals()
  document.cookie = `${KEY}=; Max-Age=0; Path=/`
  localStorage.clear()
  sessionStorage.clear()
})

describe('AuthProvider session lifetime', () => {
  it('keeps the OAuth handoff for other tabs until sign-out, then stays signed out on reload', async () => {
    document.cookie = `${KEY}=first; Path=/`
    await mount()
    expect(auth.isLoggedIn).toBe(true)
    expect(document.cookie).toContain(`${KEY}=first`)
    act(() => auth.logout())
    expect(auth).toMatchObject(signedOut)
    await act(async () => root.render(null))
    await mount()
    expect(auth).toMatchObject(signedOut)
    expect(getAuthToken()).toBeNull()
    expect(request).toHaveBeenCalledTimes(1)
  })

  it.each([401, 403])('does not re-promote a handoff rejected with %i', async status => {
    document.cookie = `${KEY}=first; Path=/`
    request.mockResolvedValueOnce(new Response(null, { status }))
    await mount()
    expect(auth).toMatchObject(signedOut)
    expect(document.cookie).not.toContain(KEY)
    expect(getAuthToken()).toBeNull()
  })

  it('retries an unconfirmed handoff on the next mount after a network failure', async () => {
    document.cookie = `${KEY}=first; Path=/`
    request.mockRejectedValueOnce(new TypeError('offline'))
    await mount()
    expect(auth).toMatchObject({ ...signedOut, token: 'first' })
    expect(document.cookie).toContain(`${KEY}=first`)
    await act(async () => root.render(null))
    await mount()
    expect(auth).toMatchObject({ token: 'first', user: { id: 'alice' }, isLoggedIn: true })
  })

  it('ignores a superseded StrictMode check that finishes after sign-out', async () => {
    storeAuthToken('first')
    const finish = delayResponse()
    await mount(true)
    expect(auth.isLoggedIn).toBe(true)
    act(() => auth.logout())
    await finish(Response.json({ id: 'alice' }))
    expect(auth).toMatchObject(signedOut)
  })

  it('does not clear shared storage for a check that completed after unmount', async () => {
    storeAuthToken('first')
    const finish = delayResponse()
    await mount()
    await act(async () => root.render(null))
    await finish(new Response(null, { status: 401 }))
    expect(getAuthToken()).toBe('first')
  })

  it('does not erase a newer OAuth handoff before the storage event arrives', async () => {
    storeAuthToken('first')
    const finish = delayResponse()
    await mount()
    document.cookie = `${KEY}=second; Path=/`
    localStorage.setItem(KEY, 'second')
    await finish(new Response(null, { status: 401 }))
    expect(getAuthToken()).toBe('second')
    expect(document.cookie).toContain(`${KEY}=second`)
  })

  it('does not report a login after Lyra clears the token in this tab', async () => {
    document.cookie = `${KEY}=first; Path=/`
    setLoginPending('lyra')
    const finish = delayResponse()
    await mount()
    act(() => storeAuthToken(null))
    await finish(Response.json({ id: 'alice' }))
    expect(auth).toMatchObject(signedOut)
    expect(peekLoginPending()).toEqual({ src: 'lyra' })
  })

  it('clears the confirmed profile when another tab signs out', async () => {
    storeAuthToken('first')
    await mount()
    expect(auth.isLoggedIn).toBe(true)
    replaceInOtherTab(null)
    expect(auth).toMatchObject(signedOut)
  })

  it.each([false, true])('only shows data from the new session when another tab changes accounts (logout first: %s)', async logoutFirst => {
    storeAuthToken('first')
    await mount()
    expect(initialUser).toBe('alice')
    if (logoutFirst) replaceInOtherTab(null)
    const finish = delayResponse()
    replaceInOtherTab('second')
    expect(auth).toMatchObject({ token: 'second', isLoading: true, isLoggedIn: false, user: null })
    await finish(Response.json({ id: 'bob' }))
    expect(auth).toMatchObject({ token: 'second', user: { id: 'bob' }, isLoggedIn: true })
    expect(initialUser).toBe('bob')
  })

  it.each([false, true])('keeps the page when the same account signs in again in another tab (logout first: %s)', async logoutFirst => {
    storeAuthToken('first')
    await mount()
    if (logoutFirst) replaceInOtherTab(null)
    const finish = delayResponse()
    replaceInOtherTab('renewed')
    await finish(Response.json({ id: 'alice' }))
    expect(auth).toMatchObject({ token: 'renewed', user: { id: 'alice' }, isLoggedIn: true })
    expect(mounts).toBe(1)
  })

  it('keeps the page when another tab renews a login that had expired before the visit', async () => {
    storeAuthToken('first')
    request.mockResolvedValueOnce(new Response(null, { status: 401 }))
    await mount()
    expect(auth).toMatchObject(signedOut)
    const finish = delayResponse()
    replaceInOtherTab('renewed')
    await finish(Response.json({ id: 'alice' }))
    expect(auth.isLoggedIn).toBe(true)
    expect(mounts).toBe(1)
  })

  it.each(['unconfirmed', 'superseded'])('replaces what children loaded with an %s token of an unknown account', async kind => {
    storeAuthToken('first')
    if (kind === 'unconfirmed') request.mockResolvedValueOnce(new Response(null, { status: 503 }))
    else delayResponse()
    await mount()
    const finish = delayResponse()
    replaceInOtherTab('second')
    await finish(Response.json({ id: 'bob' }))
    expect(auth.user?.id).toBe('bob')
    expect(mounts).toBe(2)
  })

  it('does not finish a newer check when the previous check fails', async () => {
    storeAuthToken('first')
    const old = delayResponse()
    const latest = delayResponse()
    await mount()
    replaceInOtherTab('second')
    await old(new Response(null, { status: 503 }))
    expect(auth).toMatchObject({ token: 'second', isLoading: true, user: null })
    await latest(Response.json({ id: 'bob' }))
    expect(auth).toMatchObject({ token: 'second', user: { id: 'bob' }, isLoading: false })
  })

  it('keeps the session usable for this visit when the browser refuses storage writes', async () => {
    document.cookie = `${KEY}=first; Path=/`
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    await mount()
    expect(auth).toMatchObject({ token: 'first', user: { id: 'alice' }, isLoggedIn: true })
    expect(getAuthToken()).toBeNull()
    act(() => auth.logout())
    expect(auth).toMatchObject(signedOut)
    expect(document.cookie).not.toContain(KEY)
  })

  it('signs out after a quota error prevented replacement of an earlier login', async () => {
    storeAuthToken('first')
    document.cookie = `${KEY}=second; Path=/`
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    await mount()
    expect(auth).toMatchObject({ token: 'second', isLoggedIn: true })
    act(() => auth.logout())
    expect(auth).toMatchObject(signedOut)
    expect(getAuthToken()).toBeNull()
  })

  it('keeps a newer login when the old profile signs out before its storage event', async () => {
    storeAuthToken('first')
    await mount()
    document.cookie = `${KEY}=second; Path=/`
    localStorage.setItem(KEY, 'second')
    act(() => auth.logout())
    expect(getAuthToken()).toBe('second')
    expect(document.cookie).toContain(`${KEY}=second`)
  })

  it('keeps the public login and credit actions scoped to the current session', async () => {
    await mount()
    await act(async () => auth.login('first'))
    act(() => auth.updateCredits(7))
    expect(auth.user?.credits).toBe(7)
    request.mockResolvedValueOnce(Response.json({ credits: 5, is_unlimited: false }))
    await act(async () => auth.refreshCredits())
    expect(auth.user?.credits).toBe(5)
    const finish = delayResponse()
    const pending = auth.refreshCredits()
    act(() => auth.logout())
    await finish(Response.json({ credits: 3, is_unlimited: false }))
    await pending
    expect(auth).toMatchObject(signedOut)
  })
})
