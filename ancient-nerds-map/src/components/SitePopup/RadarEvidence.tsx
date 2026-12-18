import { useEffect, useState } from 'react'
import { config } from '../../config'
import { refreshed } from '../../services/radarGlobe'

interface Proof {
  event_id: string
  deep_url: string
  channel_name: string
  timestamp_seconds: number
  published_at: string | null
}

function stamp(seconds: number) {
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
}

export function RadarEvidence({ id }: { id: string }) {
  const [data, setData] = useState<{ id: string, published_at?: string, evidence: Proof[] }>()
  useEffect(() => {
    if (!/^[\da-f-]{36}$/i.test(id)) return
    let current: AbortController | undefined
    async function load() {
      current?.abort()
      const request = current = new AbortController()
      try {
        const response = await fetch(config.api.baseUrl + '/radar/sites/' + id + '/evidence', {
          signal: request.signal, cache: 'no-store',
        })
        if (!response.ok) throw new Error()
        const result = await response.json()
        if (!request.signal.aborted) setData({ ...result, id })
      } catch {
        if (!request.signal.aborted) setData(undefined)
      }
    }
    void load()
    window.addEventListener(refreshed, load)
    return () => { current?.abort(); window.removeEventListener(refreshed, load) }
  }, [id])
  if (data?.id !== id || (!data.published_at && !data.evidence?.length)) return null
  return (
    <section aria-label="Radar sources" style={{ fontSize: 13, margin: '8px 0', padding: '10px 12px', borderLeft: '2px solid #27d8b0', background: '#27d8b00a' }}>
      <strong>{data.published_at ? 'Radar discovery · ' + new Date(data.published_at).toLocaleDateString() : 'New video evidence'}</strong>
      {data.evidence.map(proof => (
        <a key={proof.event_id} href={proof.deep_url} target="_blank" rel="noopener noreferrer"
           style={{ display: 'block', color: '#58e6c6', marginTop: 6 }}>
          {proof.channel_name} · {stamp(proof.timestamp_seconds)}
          {proof.published_at && ' · ' + new Date(proof.published_at).toLocaleDateString()} ↗
        </a>
      ))}
    </section>
  )
}
