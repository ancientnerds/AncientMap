import { useEffect, useState } from 'react'
import type { CardData } from '../../types/cards'
import { apiFetch } from '../../utils/cardApi'
import { CardTile, CardDetail } from './CardTile'
import { RARITY_TIERS } from '../../constants/rarity'

interface CollectionPage {
  cards: CardData[]
  total: number
  pages: number
}

interface CollectionBrowserProps {
  token: string | null
  /** 'browse' = normal collection view; 'pick' = adds [+] button, dims cards in excludeIds */
  mode?: 'browse' | 'pick'
  /** Card IDs to dim/mark as already selected (pick mode) */
  excludeIds?: Set<string>
  /** Called when user clicks [+] on a card (pick mode) */
  onPick?: (card: CardData) => void
}

export default function CollectionBrowser({ token, mode = 'browse', excludeIds, onPick }: CollectionBrowserProps) {
  const [result, setResult] = useState<CollectionPage | 'loading' | 'failed'>('loading')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<CardData | null>(null)
  const [rarity, setRarity] = useState<number | null>(null)
  const [search, setSearch] = useState('')

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    setResult('loading')
    const params = new URLSearchParams({ page: String(page), per_page: '50' })
    if (rarity != null) params.set('rarity', String(rarity))
    if (search.trim()) params.set('q', search.trim())
    apiFetch<CollectionPage>(
      `/cards/collection?${params}`, token, { signal: controller.signal },
    ).then(data => {
      if (controller.signal.aborted) return
      setResult(Array.isArray(data.cards) && Number.isInteger(data.total) && Number.isInteger(data.pages)
        ? data : 'failed')
    }).catch(() => {
      if (!controller.signal.aborted) setResult('failed')
    })
    return () => controller.abort()
  }, [token, page, rarity, search])

  return (
    <div className="cards-section">
      <div className="cards-toolbar">
        <span className="cards-count">{typeof result === 'object' && `${result.total} cards`}</span>
        <input
          type="text"
          className="collection-search"
          placeholder="Search cards..."
          aria-label="Search cards"
          maxLength={200}
          value={search}
          onChange={e => { setSearch(e.target.value); setPage(1) }}
        />
        <select value={rarity ?? ''} onChange={e => { setRarity(e.target.value ? Number(e.target.value) : null); setPage(1) }}>
          <option value="">All rarities</option>
          {Object.entries(RARITY_TIERS).map(([id, tier]) => <option key={id} value={id}>{tier.name}</option>)}
        </select>
      </div>
      {result === 'loading' ? (
        <div className="cards-loading">Loading...</div>
      ) : result === 'failed' ? (
        <div role="alert">Could not load your collection. Please try again.</div>
      ) : result.cards.length === 0 ? (
        <div className="cards-empty">
          {!search.trim() && rarity === null && result.total === 0 ? 'No cards yet. Open packs or claim your starter deck!' : 'No matching cards.'}
        </div>
      ) : (
        <>
          <div className="cards-grid">
            {result.cards.map(c => {
              const inDeck = excludeIds?.has(c.site_id)
              return (
                <div key={c.site_id} className={inDeck ? 'card-tile-dimmed' : ''}>
                  <CardTile
                    card={c}
                    onClick={mode === 'browse' ? () => setSelected(c) : undefined}
                    action={mode === 'pick' ? (
                      <button
                        className="card-pick-btn"
                        onClick={e => { e.stopPropagation(); onPick?.(c) }}
                        disabled={inDeck || !onPick}
                      >
                        {inDeck ? '\u2713' : '+'}
                      </button>
                    ) : undefined}
                  />
                </div>
              )
            })}
          </div>
          {result.pages > 1 && (
            <div className="cards-pagination">
              <button disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Prev</button>
              <span>Page {page} / {result.pages}</span>
              <button disabled={page >= result.pages} onClick={() => setPage(p => p + 1)}>Next</button>
            </div>
          )}
        </>
      )}
      {selected && <CardDetail card={selected} onClose={() => setSelected(null)} />}
    </div>
  )
}
