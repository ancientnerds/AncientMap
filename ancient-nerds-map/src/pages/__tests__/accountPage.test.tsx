/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AuthProvider } from '../../contexts/AuthContext'
import { AUTH_TOKEN_KEY } from '../../contexts/authToken'
import AccountPage from '../AccountPage'

vi.mock('../../config', () => ({ config: { api: { baseUrl: '/api' } } }))
vi.mock('../../components/layout/PageHeader', () => ({ default: () => null }))
vi.mock('../../components/AchievementToast', () => ({ default: () => null, handleAchievementResponse: vi.fn() }))

let root: Root
let host: HTMLDivElement
const usersPath = '/api/auth/admin/users'
const countPath = usersPath + '/count-by-role'
const grantsPath = '/api/auth/admin/credits'
const creditsPath = '/api/auth/credits'
const achievementsPath = '/api/cards/achievements'
const achievement = { id: 'one', name: 'Discovered', tier: 'gold', unlocked: true, claimed: false }
let routes: Record<string, (url: URL) => Response | Promise<Response>>
const request = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = new URL(url, 'http://localhost')
  return routes[u.pathname](u)
})

function hold(path: string) {
  let release!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { release = resolve })
  routes[path] = () => pending
  return (data: unknown) => act(async () => release(Response.json(data)))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', request)
  request.mockClear()
  host = document.createElement('div')
  root = createRoot(host)
  localStorage.setItem(AUTH_TOKEN_KEY, 'initial')
  routes = {
    '/api/auth/me': () => Response.json({
      id: 'founder', username: 'Founder', credits: 12, roles: [], is_founder: true,
    }),
    [usersPath]: () => Response.json({ users: [
      { id: 'A', username: 'Alice', credits: 10, is_unlimited: false, roles: [] },
      { id: 'B', username: 'Bob', credits: 22, is_unlimited: false, roles: [] },
    ] }),
    [creditsPath]: () => Response.json({ credits: 12, is_unlimited: false, usage: [], grants: [] }),
    [countPath]: () => Response.json({ count: 2, max_amount: 5000 }),
    '/api/interactions/me/likes': () => Response.json([]),
    '/api/interactions/me/bookmarks': () => Response.json([]),
    '/api/cards/player-stats': () => Response.json({ total_cards: 1, has_claimed_starter: true }),
    '/api/cards/collection': () => Response.json({ cards: [], pages: 0, total: 0 }),
    [achievementsPath]: () => Response.json({ achievements: [achievement] }),
    [achievementsPath + '/check']: () => Response.json({ achievements_unlocked: [] }),
  }
})
afterEach(async () => {
  await act(async () => root.unmount())
  localStorage.removeItem(AUTH_TOKEN_KEY)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function render(tab = 'admin') {
  history.replaceState(null, '', '/account.html#' + tab)
  await act(async () => root.render(<AuthProvider><AccountPage /></AuthProvider>))
}

async function click(selector: string, index = 0) {
  await act(async () => host.querySelectorAll<HTMLElement>(selector)[index].click())
}

async function input(selector: string, value: string) {
  const field = host.querySelector<HTMLInputElement | HTMLSelectElement>(selector)!
  const proto = field instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(field, value)
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}

async function preview() {
  await render()
  await click('.admin-bulk-section .account-expand-btn')
  await input('.admin-bulk-select', host.querySelector<HTMLSelectElement>('.admin-bulk-select')!.options[1].value)
  await click('.admin-bulk-controls button')
}

it('opens the profile for a non-founder following an admin link', async () => {
  routes['/api/auth/me'] = () => Response.json({ id: 'other', username: 'Other', roles: [], is_founder: false })
  await render('admin')
  expect(host.querySelector('.admin-panel')).toBeNull()
  expect(request.mock.calls.some(([url]) => url.startsWith(usersPath))).toBe(false)
  expect(host.querySelector('.account-username')?.textContent).toBe('Other')
})

it('reports the confirmed balance when a removal is limited to the remaining credits', async () => {
  routes[grantsPath] = () => Response.json({ new_credits: 0, is_unlimited: false })
  await render()
  await click('.admin-user-row')
  await click('.action-dropdown-trigger')
  await click('.action-dropdown-item', 2)
  await click('.admin-credit-form .admin-apply-btn')
  const message = host.querySelector('.admin-success')?.textContent
  expect(message).toContain('Alice')
  expect(message).toContain('now 0')
  expect(message).not.toContain('decreased by 100')
})

it('keeps Bob’s balance and unlimited controls when Alice’s adjustment arrives late', async () => {
  const finish = hold(grantsPath)
  await render()
  await click('.admin-user-row')
  await click('.admin-shortcut-btn.set')
  await click('.admin-user-row', 1)
  await finish({ new_credits: 10, is_unlimited: true })
  expect(host.querySelector('.admin-credit-form-header')?.textContent).toContain('Bob(current: 22)')
  expect(host.querySelector('.admin-shortcut-btn.set')).not.toBeNull()
  expect(host.querySelector('.admin-user-credits')?.textContent).toBe('∞')
})

it.each(['role', 'amount'])('discards a delayed preview after editing the %s', async field => {
  const finish = hold(countPath)
  await preview()
  if (field === 'amount') await input('.admin-bulk-controls input', '15')
  else await input('.admin-bulk-select', host.querySelector<HTMLSelectElement>('.admin-bulk-select')!.options[2].value)
  await finish({ count: 99, max_amount: 5000 })
  expect(host.querySelector('.admin-bulk-preview')).toBeNull()
})

it('only enables Apply for a valid preview and refreshes the selected balance after the grant', async () => {
  await preview()
  await click('.admin-user-row')
  const role = host.querySelector<HTMLSelectElement>('.admin-bulk-select')!.value
  routes[usersPath] = () => Response.json({ users: [{ id: 'A', username: 'Alice', credits: 110, roles: [] }] })
  routes[grantsPath + '/bulk'] = () => Response.json({ affected: 2 })
  await click('.admin-bulk-preview button')
  const post = request.mock.calls.find(([url]) => url.endsWith('/bulk'))
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ role_id: role, amount: 100 })
  expect(host.querySelector('.admin-credit-form-current')?.textContent).toContain('110')
})

it('previews and requests no more than the server grants to each user', async () => {
  await preview()
  await input('.admin-bulk-controls input', '5001')
  await click('.admin-bulk-controls button')
  expect(host.querySelector('.admin-bulk-preview')?.textContent).toContain(`+${(5000).toLocaleString()} credits`)
  routes[grantsPath + '/bulk'] = () => Response.json({ affected: 2 })
  await click('.admin-bulk-preview button')
  const post = request.mock.calls.find(([url]) => url.endsWith('/bulk'))
  expect(JSON.parse(String(post?.[1]?.body)).amount).toBe(5000)
})

it('does not confirm a requested bulk amount when the server only confirms a recipient count', async () => {
  await preview()
  await input('.admin-bulk-controls input', '10000001')
  await click('.admin-bulk-controls button')
  routes[grantsPath + '/bulk'] = () => Response.json({ affected: 2 })
  await click('.admin-bulk-preview button')
  const message = host.querySelector('.admin-success')?.textContent
  expect(message).toContain('2 Founder users')
  expect(message).not.toContain('10000001')
})

it.each(['individual', 'bulk'])('does not report success for an incomplete %s grant response', async kind => {
  if (kind === 'bulk') {
    await preview()
    routes[grantsPath + '/bulk'] = () => Response.json({})
    await click('.admin-bulk-preview button')
  } else {
    routes[grantsPath] = () => Response.json({ new_credits: 0 })
    await render()
    await click('.admin-user-row')
    await click('.admin-credit-form .admin-apply-btn')
  }
  expect(host.querySelector('.admin-success')).toBeNull()
  expect(host.querySelector('.admin-error')?.textContent).toMatch(/confirm/i)
})

it.each([
  () => new Response(null, { status: 503 }),
  () => Response.json({}),
  () => Response.json({ count: 2 }),
])(
  'shows a failed or incomplete preview and never enables a grant', async response => {
    routes[countPath] = response
    await preview()
    expect(host.querySelector('.admin-error')?.textContent).toMatch(/preview/i)
    expect(host.querySelector('.admin-bulk-preview')).toBeNull()
  },
)

it('keeps a missing amount distinct from an explicit zero and never truncates fractions', async () => {
  await render()
  await click('.admin-user-row')
  await click('.action-dropdown-trigger')
  await click('.action-dropdown-item', 1)
  const apply = host.querySelector<HTMLButtonElement>('.admin-credit-form .admin-apply-btn')!
  for (const invalid of ['', '2.5', '-2']) {
    await input('.admin-credit-form input', invalid)
    expect(apply.disabled).toBe(true)
  }
  await input('.admin-credit-form input', '0')
  expect(apply.disabled).toBe(false)
  routes[grantsPath] = () => Response.json({ new_credits: 0, is_unlimited: false })
  await click('.admin-credit-form .admin-apply-btn')
  const post = request.mock.calls.find(([url]) => url.endsWith(grantsPath))
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ user_id: 'A', action: 'set', amount: 0 })
})

it('retains the search term with a role filter and ignores stale search results', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const finish = hold(usersPath)
  await render()
  await input('.admin-search', 'Bob')
  const queries: URLSearchParams[] = []
  routes[usersPath] = url => {
    queries.push(url.searchParams)
    return Response.json({ users: [] })
  }
  await click('.admin-role-chip')
  await act(async () => { vi.advanceTimersByTime(310) })
  await finish({ users: [{ id: 'A', username: 'Alice', credits: 10, roles: [] }] })
  expect(queries.map(q => q.get('q'))).toEqual(['Bob'])
  expect(queries[0].has('role')).toBe(true)
  expect(host.querySelector('.admin-user-row')).toBeNull()
})

it('never describes failed user and account requests as empty data', async () => {
  const unavailable = () => new Response(null, { status: 503 })
  routes[usersPath] = unavailable
  routes[creditsPath] = unavailable
  routes['/api/cards/player-stats'] = unavailable
  routes['/api/interactions/me/likes'] = unavailable
  routes['/api/interactions/me/bookmarks'] = () => Promise.reject(new Error('offline'))
  routes['/api/cards/collection'] = unavailable
  await render()
  expect.soft(host.textContent).not.toContain('No users found')
  await click('.account-tab')
  expect.soft(host.textContent).toMatch(/could not load.*credit/i)
  expect.soft(host.textContent).toMatch(/could not load.*stats/i)
  for (const tab of [1, 2, 4]) {
    await click('.account-tab', tab)
    expect.soft(host.querySelector('[role=alert]')?.textContent ?? '').toMatch(/could not load/i)
    expect.soft(host.textContent).not.toMatch(/No (liked sites|bookmarked sites|cards) yet/)
  }
})

it.each(['collection', 'empires'])('opens the site cards without an empire card section at #%s', async hash => {
  await render(hash)
  expect(host.querySelector('.account-tab.active')?.textContent).toContain('Collection')
  expect(host.querySelector('.collection-search')).not.toBeNull()
  expect(host.textContent).not.toMatch(/empire card/i)
  expect(request.mock.calls.some(([url]) => url.includes('/cards/empires'))).toBe(false)
  expect(host.querySelector('[role=alert]')).toBeNull()
})

it('keeps true empty results distinct from loading and failed requests', async () => {
  const finish = hold('/api/interactions/me/likes')
  await render('likes')
  expect(host.textContent).not.toContain('No liked sites')
  await finish([])
  expect(host.textContent).toContain('No liked sites')
})

it('reports failed achievements instead of waiting forever', async () => {
  routes[achievementsPath] = () => new Response(null, { status: 500 })
  await render('achievements')
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/achievements/i)
  expect(host.textContent).not.toContain('Loading achievements')
})

it('clears private results when a different member signs in from another tab', async () => {
  routes['/api/interactions/me/likes'] = () => Response.json([{ id: '1', name: 'First site' }])
  await render('likes')
  expect(host.textContent).toContain('First site')
  routes['/api/auth/me'] = () => Response.json({ id: 'other', username: 'Other', roles: [] })
  hold('/api/interactions/me/likes')
  await act(async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'next')
    window.dispatchEvent(new StorageEvent('storage', { key: AUTH_TOKEN_KEY }))
  })
  expect(host.textContent).not.toContain('First site')
  expect(host.textContent).toContain('Loading likes')
})

it('reports a rejected achievement claim without marking it as claimed', async () => {
  routes[achievementsPath + '/one/claim'] = () => Response.json({ detail: 'Claim refused' }, { status: 400 })
  await render('achievements')
  await click('.achievement-claim-btn')
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/claim/i)
  expect(host.querySelector('.achievement-claimed-badge')).toBeNull()
})

it('retains the list and reports when the retroactive achievement check failed', async () => {
  routes[achievementsPath + '/check'] = () => new Response(null, { status: 429 })
  await render('achievements')
  expect(host.textContent).toContain(achievement.name)
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/check/i)
})

it('does not let an old achievement list overwrite the refreshed one', async () => {
  const finish = hold(achievementsPath)
  routes[achievementsPath + '/check'] = () => {
    routes[achievementsPath] = () => Response.json({ achievements: [achievement] })
    return Response.json({ achievements_unlocked: [achievement] })
  }
  await render('achievements')
  await finish({ achievements: [] })
  expect(host.textContent).toContain(achievement.name)
})

it('keeps the achievements in place while a claim re-reads them, also when that fails', async () => {
  const other = { ...achievement, id: 'two', name: 'Mapped' }
  routes[achievementsPath] = () => Response.json({ achievements: [achievement, other] })
  routes[achievementsPath + '/one/claim'] = () => Response.json({ credits: 5 })
  routes[achievementsPath + '/two/claim'] = routes[achievementsPath + '/one/claim']
  await render('achievements')
  const finish = hold(achievementsPath)
  await click('.achievement-claim-btn')
  // The stored claim cannot be sent again, and the next one stays where it was.
  expect(host.querySelectorAll('.achievement-card')).toHaveLength(2)
  expect(host.querySelectorAll('.achievement-claim-btn')).toHaveLength(1)
  expect(host.querySelector('.claimed')?.textContent).toContain('Discovered')
  await finish({ achievements: [{ ...achievement, claimed: true }, other, { ...other, id: 'three', name: 'Rewarded' }] })
  expect(host.textContent).toContain('Rewarded')

  routes[achievementsPath] = () => new Response(null, { status: 503 })
  await click('.achievement-claim-btn')
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/could not load achievements/i)
  expect(host.querySelectorAll('.achievement-card')).toHaveLength(3)
  expect(host.querySelectorAll('.claimed')).toHaveLength(2)
})

it('keeps balance, history and stats in view while a daily reward re-reads them, also when that fails', async () => {
  routes[creditsPath] = () => Response.json({
    credits: 12, is_unlimited: false, usage: [], grants: [{ amount: 5, reason: 'card_daily', created_at: '2026-10-09' }],
  })
  routes['/api/cards/player-stats'] = () => Response.json({ total_cards: 1, has_claimed_starter: false })
  routes['/api/cards/daily'] = () => Response.json({ credits: 5, daily_streak: 1 })
  await render('profile')
  const expectValues = () => {
    expect(host.querySelector('.account-credits-value')?.textContent).toBe('12')
    expect(host.querySelector('.account-table')).not.toBeNull()
    expect(host.querySelector('.account-card-stats-grid')).not.toBeNull()
  }
  const starter = () => host.querySelector<HTMLButtonElement>('.starter')!
  expect(starter().disabled).toBe(false)

  hold(creditsPath)
  hold('/api/cards/player-stats')
  await click('.daily')
  expectValues()
  expect(starter().disabled).toBe(true)

  routes[creditsPath] = () => new Response(null, { status: 503 })
  routes['/api/cards/player-stats'] = routes[creditsPath]
  await click('.daily')
  expectValues()
  expect(host.textContent).toMatch(/could not load credits/i)
  expect(host.textContent).toMatch(/could not load card game stats/i)
})

it('offers no credit adjustment while the balances are read again', async () => {
  await preview()
  await click('.admin-user-row')
  routes[grantsPath + '/bulk'] = () => Response.json({ affected: 2 })
  const finish = hold(usersPath)
  await click('.admin-bulk-preview button')
  expect(host.querySelector('.admin-credit-form')).toBeNull()
  expect(host.querySelector('.admin-user-row')).toBeNull()
  await finish({ users: [{ id: 'A', username: 'Alice', credits: 110, roles: [] }] })
  expect(host.querySelector('.admin-credit-form-current')?.textContent).toContain('110')
})

it('does not silently convert an incomplete credit history to no activity', async () => {
  routes[creditsPath] = () => Response.json({ credits: 5, is_unlimited: false })
  await render('profile')
  expect(host.querySelector('[role=alert]')?.textContent).toMatch(/credit/i)
})

it('refreshes both the balance and history after a daily reward', async () => {
  await render('profile')
  routes['/api/cards/daily'] = () => Response.json({ credits: 5, daily_streak: 1 })
  routes[creditsPath] = () => Response.json({
    credits: 17, is_unlimited: false, usage: [],
    grants: [{ amount: 5, reason: 'card_daily', created_at: '2026-10-10' }],
  })
  await click('.daily')
  expect(host.querySelector('.account-credits-value')?.textContent).toBe('17')
  expect(host.textContent).toContain('card_daily')
})
