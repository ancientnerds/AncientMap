// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import DbAuditPage from '../DbAuditPage'
import { rebuildStaticData } from '../../utils/staticRebuild'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: { is_founder: true }, token: 'test' }) }))
vi.mock('../../components/layout/PageHeader', () => ({ default: ({ rightSection }: { rightSection: ReactNode }) => rightSection }))
vi.mock('../../components/SitePopupOverlay', () => ({ SitePopupOverlay: () => null }))
vi.mock('../../components/SiteCard', () => ({ viewOnGlobe: vi.fn() }))
vi.mock('../../components/SiteForm', () => ({ default: () => null }))
vi.mock('../../data/sites', () => ({ resolvePeriod: () => 'Unknown' }))
vi.mock('../../utils/staticRebuild', () => ({ rebuildStaticData: vi.fn(async () => 'ok') }))

class Reader {
  result = ''
  onload?: () => void
  onerror?: () => void
  abort = vi.fn()
  readAsText() { reader = this }
  finish(text: string) {
    this.result = text
    act(() => this.onload?.())
  }
}
let reader: Reader
let host: HTMLDivElement
let root: Root
let batches: { sites: Record<string, unknown>[] }[]
let auditStatus: number
let refErrors: number
let snapshotId: string | null
let failBatch: number | null
let rejectValidation: boolean
let missingCounts: boolean
let pendingAudit: Promise<Response> | null
const select = (selector: string) => host.querySelector<HTMLButtonElement>(selector)!
const click = (selector: string) => act(() => select(selector).click())
const apply = '.db-modal-upload .db-btn-commit'
function choose(name = 'sites.csv') {
  const input = select('#upload-file-input')
  Object.defineProperty(input, 'files', { value: [new File([], name)] })
  act(() => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  return reader
}

beforeEach(async () => {
  batches = []
  auditStatus = 200
  refErrors = 0
  snapshotId = 'snapshot'
  failBatch = null
  rejectValidation = false
  missingCounts = false
  pendingAudit = null
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('FileReader', Reader)
  vi.stubGlobal('alert', vi.fn())
  vi.stubGlobal('confirm', vi.fn(() => false))
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const sites = ['Hill', 'Twin', 'Twin'].map((n, i) => ({
    id: 'site-' + i, n, s: 'ancient_nerds', la: i + 1, lo: 2, d: 'Old ' + i,
    rf: [{ u: 'https://example.org/a', t: 'Museum', d: 'example.org', k: 'museum' }],
  }))
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.includes('/sites/all?')) return Response.json({ sites })
    if (url.includes('/vector-sync/status')) return Response.json({}, { status: 503 })
    if (url.includes('/sites/snapshots/create')) return Response.json({ snapshot_id: snapshotId, row_count: sites.length })
    if (url.includes('/sites/batch-upload')) {
      batches.push(JSON.parse(String(init?.body)))
      if (missingCounts) return Response.json({ errors: [] })
      if (rejectValidation) return Response.json({ detail: [{ msg: 'Invalid site ID', loc: ['body', 'sites', 0, 'existing_id'] }] }, { status: 422 })
      if (failBatch === batches.length) return Response.json({ detail: 'Site no longer exists' }, { status: 409 })
      const { sites: sent } = batches[batches.length - 1]
      const updated = sent.filter(site => site.existing_id).length
      return Response.json({ inserted: sent.length - updated, updated, errors: [], reflinks_errors: refErrors })
    }
    if (url.includes('/sites/mark-audited')) return pendingAudit ?? Response.json({ marked: 3 }, { status: auditStatus })
    return Response.json({ pins: {}, snapshots: [] })
  }))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root.render(<DbAuditPage />))
  click('.db-upload-btn')
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it('sends an existing-site text edit without inventing coordinates, even when matched by name', async () => {
  choose().finish('name,description\nHill,Revised')
  await act(async () => select(apply).click())
  expect(batches).toHaveLength(1)
  expect(batches[0].sites[0]).toMatchObject({ existing_id: 'site-0', description: 'Revised' })
  expect(batches[0].sites[0].lat).toBeUndefined()
  expect(batches[0].sites[0].lon).toBeUndefined()
})

it('keeps invalid rows out of uploads even when their names match existing sites', async () => {
  choose().finish('name,lat,lon,description\nHill,5,,Changed\nNew,,,Missing\nGood,1,2,New')
  expect(select('.nv-fail')?.textContent).toContain('2')
  expect(select('.db-upload-diff').textContent).toMatch(/coordinates/i)
  await act(async () => select(apply).click())
  expect(batches[0].sites.map(row => row.name)).toEqual(['Good'])
})

it('requires explicit IDs for duplicate names and never silently matches a missing ID by name', () => {
  choose().finish('id,name,lat,lon,description\n,Twin,1,2,New\nmissing,Hill,1,2,New')
  expect(select(apply).disabled).toBe(true)
  expect(select('.nv-fail').textContent).toContain('2')
  expect(select('.db-upload-diff').textContent).not.toContain('No changes detected')
})

it('previews the actual ID and catches coordinate-only edits on the first of two identically named sites', async () => {
  choose().finish('id,name,lat,lon\nsite-1,Twin,3,2')
  expect(select('.db-diff-old')?.textContent).toBe('2')
  await act(async () => select(apply).click())
  expect(batches[0].sites[0]).toMatchObject({ existing_id: 'site-1', lat: 3, lon: 2 })
})

it('recovers the picker after a read failure, empty file or malformed JSON', () => {
  const broken = choose()
  act(() => broken.onerror?.())
  expect(alert).toHaveBeenCalledTimes(1)
  choose().finish('name,lat,lon\n')
  expect(alert).toHaveBeenCalledTimes(2)
  choose('sites.json').finish('{')
  expect(alert).toHaveBeenCalledTimes(3)
  expect(select('#upload-file-input')).toBeTruthy()
  expect(select(apply).disabled).toBe(true)
})

it('ignores a late read from a cancelled upload', () => {
  const previous = choose()
  click('.db-modal-upload .db-btn-cancel')
  click('.db-upload-btn')
  choose().finish('name,lat,lon\nFresh,1,2')
  previous.finish('name,lat,lon\nStale,1,2')
  expect(select('.db-diff-name').textContent).toBe('Fresh')
})

it('accepts uppercase extensions and discards the old file when the modal closes', () => {
  choose('FRESH.CSV').finish('name,lat,lon\nFresh,1,2')
  expect(select('.db-diff-name').textContent).toBe('Fresh')
  click('.db-modal-upload .db-modal-close')
  click('.db-upload-btn')
  expect(select(apply).disabled).toBe(true)
  expect(select('#upload-file-input')).toBeTruthy()
})

it('reports failed reference writes in an otherwise successful batch', async () => {
  refErrors = 1
  choose('sites.json').finish(JSON.stringify([{ name: 'Hill', reference_links: [{ url: 'https://example.org' }] }]))
  await act(async () => select(apply).click())
  expect(alert).toHaveBeenCalledWith(expect.stringMatching(/reference/i))
  expect(rebuildStaticData).toHaveBeenCalledOnce()
})

it('does not re-score existing reference links on an unrelated text update', async () => {
  const reference_links = [{ url: 'https://example.org/a', title: 'Museum', domain: 'example.org', link_type: 'museum' }]
  choose('sites.json').finish(JSON.stringify([{ name: 'Hill', description: 'Revised', reference_links }]))
  await act(async () => select(apply).click())
  expect(batches[0].sites[0].reference_links).toBeNull()
})

it('shows a rejected first batch and retains it for correction', async () => {
  failBatch = 1
  choose().finish('name,description\nHill,Revised')
  await act(async () => select(apply).click())
  expect(alert).toHaveBeenCalledWith(expect.stringContaining('Site no longer exists'))
  expect(rebuildStaticData).not.toHaveBeenCalled()
  expect(select(apply).disabled).toBe(false)
})

it('explains a FastAPI validation error for a batch', async () => {
  rejectValidation = true
  choose().finish('name,description\nHill,Revised')
  await act(async () => select(apply).click())
  expect(alert).toHaveBeenCalledWith(expect.stringContaining('Invalid site ID'))
})

function editCountry() {
  click('.db-modal-upload .db-btn-cancel')
  click('.db-td-country')
  const field = host.querySelector<HTMLInputElement>('.db-inline-input')!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, 'Italy')
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
  act(() => field.blur())
  expect(select('.db-pending-count').textContent).toContain('1')
  click('.db-upload-btn')
}

it('keeps unsaved manual edits after uploading unrelated sites', async () => {
  editCountry()
  choose().finish('name,lat,lon\nNew site,1,2')
  await act(async () => select(apply).click())
  expect(batches).toHaveLength(1)
  expect(select('.db-pending-count')?.textContent).toContain('1')
})

it('compares with stored data and warns before an upload can replace a pending edit', async () => {
  editCountry()
  choose().finish('name,country\nHill,Italy')
  expect.soft(select('.db-diff-new')?.textContent).toBe('Italy')
  await act(async () => select(apply).click())
  expect.soft(confirm).toHaveBeenCalledWith(expect.stringMatching(/pending/i))
  expect.soft(batches).toHaveLength(0)
  expect(select('.db-pending-count')?.textContent).toContain('1')
  vi.mocked(confirm).mockReturnValueOnce(true)
  await act(async () => select(apply).click())
  expect(batches).toHaveLength(1)
  expect(select('.db-pending-count')).toBeNull()
})

it('reports a committed first batch and does not offer to insert it again if the next one fails', async () => {
  failBatch = 2
  choose().finish('name,lat,lon\n' + Array.from({ length: 10 }, (_, i) => 'New' + i + ',1,2').join('\n') + '\nHill,2,2')
  click('.db-upload-audited-toggle:nth-child(2)')
  await act(async () => select(apply).click())
  expect.soft(alert).toHaveBeenCalledWith(expect.stringMatching(/10 inserted[\s\S]*Site no longer exists/))
  expect.soft(rebuildStaticData).toHaveBeenCalledOnce()
  expect(fetch).not.toHaveBeenCalledWith(expect.stringContaining('mark-audited'), expect.anything())
  expect(select('.db-modal-upload')).toBeNull()
})

it('aborts the upload if a requested snapshot was not confirmed', async () => {
  snapshotId = null
  choose().finish('name,lat,lon,description\nHill,1,2,Revised')
  await act(async () => select(apply).click())
  expect(batches).toHaveLength(0)
  expect(alert).toHaveBeenCalledWith(expect.stringMatching(/snapshot/i))
  expect(rebuildStaticData).not.toHaveBeenCalled()
})

it('reports failed audit marking after a successful upload, still rebuilding the committed data', async () => {
  auditStatus = 503
  choose().finish('name,lat,lon,description\nHill,1,2,Revised')
  click('.db-upload-audited-toggle:nth-child(2)')
  await act(async () => select(apply).click())
  expect(batches).toHaveLength(1)
  expect(alert).toHaveBeenCalledWith(expect.stringMatching(/audit.*503/i))
  expect(rebuildStaticData).toHaveBeenCalledOnce()
  expect(select('.db-modal-upload')).toBeNull()
})

it('does not claim success or mark a source as audited without confirmed insert and update counts', async () => {
  missingCounts = true
  choose().finish('name,description\nHill,Revised')
  click('.db-upload-audited-toggle:nth-child(2)')
  await act(async () => select(apply).click())
  expect.soft(alert).toHaveBeenCalledWith(expect.stringMatching(/not confirmed/i))
  expect(fetch).not.toHaveBeenCalledWith(expect.stringContaining('mark-audited'), expect.anything())
})

it('counts the last partial batch as done while waiting for the audit step', async () => {
  let release!: (response: Response) => void
  pendingAudit = new Promise(resolve => { release = resolve })
  choose().finish('name,description\nHill,Revised')
  click('.db-upload-audited-toggle:nth-child(2)')
  await act(async () => select(apply).click())
  expect.soft(host.querySelectorAll('.db-upload-chunk.done')).toHaveLength(1)
  await act(async () => release(Response.json({ marked: 1 })))
})
