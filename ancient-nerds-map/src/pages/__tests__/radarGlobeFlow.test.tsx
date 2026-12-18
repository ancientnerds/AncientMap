// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { radarDefaults, rememberRadar, watchRadar, radarSites } from '../../services/radarGlobe'

const row = { id: 'a', source_id: 'lyra', name: 'Site', lat: 1, lon: 2, published_at: '2026-12-18T02:11:00Z' }
const send = (payload: unknown) => Promise.resolve({ok:true,json:async()=>payload} as Response)
const tick = () => vi.advanceTimersByTimeAsync(120_000)
afterEach(() => { vi.useRealTimers(); localStorage.clear() })

describe('reviewed public layer', () => {
  it('respects explicit opt-out across startup and reset', () => {
    expect(radarDefaults(['ancient_nerds'])).toEqual(['ancient_nerds','lyra'])
    rememberRadar(false)
    expect(radarDefaults(['ancient_nerds','lyra'])).toEqual(['ancient_nerds'])
  })
  it('only admits distinct reviewed locations', () => {
    const sites = radarSites([row,row,{...row, id:'b',published_at:null},{...row,id:'c',lat:null}])
    expect(sites.map(s => s.id)).toEqual(['a'])
  })
  it('polls revisions and replaces the whole layer on withdrawal', async () => {
    vi.useFakeTimers()
    const apply=vi.fn(), stale=vi.fn()
    const get=vi.fn().mockReturnValueOnce(send({revision:'1',sites:[row]}))
      .mockReturnValueOnce(send({revision:'1'})).mockReturnValueOnce(send({revision:'2'}))
      .mockReturnValueOnce(send({revision:'2',sites:[]}))
    const stop=watchRadar(apply,stale,get)
    await tick()
    expect(apply).toHaveBeenCalledTimes(1)
    await tick()
    expect(apply.mock.calls.at(-1)?.[0]).toEqual([])
    expect(get).toHaveBeenCalledTimes(4)
    stop()
    await tick()
    expect(get).toHaveBeenCalledTimes(4)
  })
  it('ignores a late result after returning online', async () => {
    vi.useFakeTimers()
    let resolve!: (v:Response)=>void
    const get=vi.fn().mockReturnValueOnce(new Promise<Response>(r=>{resolve=r}))
      .mockReturnValueOnce(send({revision:'8',sites:[]}))
    const apply=vi.fn()
    const stop=watchRadar(apply,vi.fn(),get)
    window.dispatchEvent(new Event('online'))
    await vi.advanceTimersByTimeAsync(1)
    resolve(await send({revision:'7',sites:[row]}))
    await vi.advanceTimersByTimeAsync(1)
    expect(apply.mock.calls.map(c=>c[0])).toEqual([[]])
    stop()
  })
  it('switches the layer off and on without a database change', async () => {
    vi.useFakeTimers()
    const apply = vi.fn()
    const get = vi.fn().mockReturnValueOnce(send({ revision: '7', sites: [row] }))
      .mockReturnValueOnce(send({ revision: '7', globe_enabled: false }))
      .mockReturnValueOnce(send({ revision: '7', globe_enabled: true }))
      .mockReturnValueOnce(send({ revision: '7', sites: [row] }))
    const stop = watchRadar(apply, vi.fn(), get)
    await tick()
    await tick()
    stop()
    expect(apply.mock.calls.map(([sites]) => sites.length)).toEqual([1, 0, 1])
  })
})
