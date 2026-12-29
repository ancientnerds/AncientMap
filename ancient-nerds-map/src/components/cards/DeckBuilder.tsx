import { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import type { CardData, DeckData, SynergyDescription } from '../../types/cards'
import { apiFetch } from '../../utils/cardApi'
import { GameCard } from './GameCard'
import CollectionBrowser from './CollectionBrowser'

interface DeckBuilderProps {
  token: string | null
}

const MAX_DECKS = 3
const MAX_CARDS = 10

export default function DeckBuilder({ token }: DeckBuilderProps) {
  return token ? <DeckEditor key={token} token={token} /> : null
}

function DeckEditor({ token }: { token: string }) {
  const [decks, setDecks] = useState<DeckData[]>([])
  const [activeDeckIdx, setActiveDeckIdx] = useState(0)
  const [deckName, setDeckName] = useState('')
  const [deckCards, setDeckCards] = useState<CardData[]>([])
  const [synergies, setSynergies] = useState<SynergyDescription[] | 'failed'>([])
  const [deckLoad, setDeckLoad] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [ready, setReady] = useState(false)
  const selection = useRef(0)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [editingName, setEditingName] = useState(false)
  const synergyTimer = useRef<ReturnType<typeof setTimeout>>()

  // Load existing decks
  const loadDecks = useCallback(async () => {
    setDeckLoad('loading')
    setReady(false)
    try {
      const data = await apiFetch<{ decks: DeckData[] }>('/cards/decks', token)
      if (!Array.isArray(data.decks)) throw new Error('Missing deck list')
      setDecks(data.decks)
      setReady(data.decks.length === 0)
      setDeckLoad('ready')
    } catch {
      setDeckLoad('failed')
    }
  }, [token])

  useEffect(() => { loadDecks() }, [loadDecks])

  // Every edit invalidates the old preview immediately, even during the debounce.
  const resetPreview = useCallback(() => {
    clearTimeout(synergyTimer.current)
    setSynergies([])
    return ++selection.current
  }, [])

  useEffect(() => {
    return () => {
      selection.current++
      clearTimeout(synergyTimer.current)
    }
  }, [])

  // When selecting a deck slot, load its cards
  const selectDeck = useCallback(async (idx: number) => {
    const request = resetPreview()
    setDeckCards([])
    setActiveDeckIdx(idx)
    setError(null)
    setSuccess(null)
    const deck = decks[idx]
    setReady(!deck?.card_ids.length)
    setDeckName(deck?.name ?? 'New Deck')
    if (!deck?.card_ids.length) return
    try {
      const params = new URLSearchParams({ per_page: String(MAX_CARDS) })
      for (const id of deck.card_ids) params.append('site_id', id)
      const data = await apiFetch<{ cards: CardData[] }>(
        `/cards/collection?${params}`, token,
      )
      if (request !== selection.current) return
      const cardMap = new Map(data.cards.map(c => [c.site_id, c]))
      const ordered = deck.card_ids.map(id => cardMap.get(id))
      if (!ordered.every((c): c is CardData => c !== undefined)) {
        setError('Could not load every card. Select this deck again to retry.')
        return
      }
      setDeckCards(ordered)
      setReady(true)
    } catch {
      if (request === selection.current) setError('Failed to load cards. Select this deck again to retry.')
    }
  }, [decks, token, resetPreview])

  useEffect(() => {
    if (decks.length > 0) selectDeck(0)
  }, [decks, selectDeck])

  // Debounced synergy preview
  const fetchSynergies = useCallback(async (cardIds: string[]) => {
    const request = selection.current
    try {
      const data = await apiFetch<{ synergies: SynergyDescription[] }>(
        '/cards/deck-synergies', token, {
          method: 'POST',
          body: JSON.stringify({ name: 'preview', card_ids: cardIds }),
        },
      )
      if (request === selection.current) setSynergies(Array.isArray(data.synergies) ? data.synergies : 'failed')
    } catch {
      if (request === selection.current) setSynergies('failed')
    }
  }, [token])

  const scheduleSynergyFetch = (cards: CardData[]) => {
    resetPreview()
    if (cards.length < 2) return
    synergyTimer.current = setTimeout(() => {
      fetchSynergies(cards.map(c => c.site_id))
    }, 500)
  }

  // Add card to deck
  const addCard = (card: CardData) => {
    if (!ready || saving) return
    if (deckCards.length >= MAX_CARDS) return
    if (deckCards.some(c => c.site_id === card.site_id)) return
    const next = [...deckCards, card]
    setDeckCards(next)
    scheduleSynergyFetch(next)
  }

  // Remove card from deck
  const removeCard = (siteId: string) => {
    if (!ready || saving) return
    const next = deckCards.filter(c => c.site_id !== siteId)
    setDeckCards(next)
    scheduleSynergyFetch(next)
  }

  // Save deck (create or update)
  const saveDeck = async () => {
    if (!ready || saving || !deckCards.length) return
    setSaving(true)
    setError(null)
    setSuccess(null)
    const cardIds = deckCards.map(c => c.site_id)
    const deck = decks[activeDeckIdx]
    try {
      if (deck) {
        // Update existing
        await apiFetch(`/cards/decks/${deck.id}`, token, {
          method: 'PUT',
          body: JSON.stringify({ name: deckName, card_ids: cardIds }),
        })
        setSuccess('Deck saved!')
      } else {
        // Create new
        await apiFetch('/cards/decks', token, {
          method: 'POST',
          body: JSON.stringify({ name: deckName, card_ids: cardIds }),
        })
        setSuccess('Deck created!')
      }
      await loadDecks()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save deck')
    } finally {
      setSaving(false)
    }
  }

  // Activate deck
  const activateDeck = async () => {
    const deck = decks[activeDeckIdx]
    if (!deck || !ready || saving) return
    setSaving(true)
    try {
      await apiFetch(`/cards/decks/${deck.id}/activate`, token, { method: 'PUT' })
      setSuccess('Deck activated!')
      await loadDecks()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to activate deck')
    } finally {
      setSaving(false)
    }
  }

  // Delete deck
  const deleteDeck = async () => {
    const deck = decks[activeDeckIdx]
    if (!deck || !ready || saving) return
    setSaving(true)
    try {
      await apiFetch(`/cards/decks/${deck.id}`, token, { method: 'DELETE' })
      setSuccess('Deck deleted')
      setDeckCards([])
      resetPreview()
      setActiveDeckIdx(0)
      await loadDecks()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to delete deck')
    } finally {
      setSaving(false)
    }
  }

  // New deck slot
  const startNewDeck = () => {
    resetPreview()
    setReady(true)
    setActiveDeckIdx(decks.length)
    setDeckName('New Deck')
    setDeckCards([])
    setError(null)
    setSuccess(null)
  }

  const currentDeck = decks[activeDeckIdx]
  const deckCardIds = useMemo(() => new Set(deckCards.map(c => c.site_id)), [deckCards])

  if (deckLoad === 'loading') return <div className="cards-loading">Loading decks...</div>
  if (deckLoad === 'failed') {
    return <div className="deck-error" role="alert">Failed to load decks. Please reload before editing.</div>
  }

  return (
    <div className="deck-builder">
      {/* Deck selector bar */}
      <div className="deck-selector-bar">
        {decks.map((d, i) => (
          <button
            key={d.id}
            disabled={saving}
            className={`deck-selector-slot ${i === activeDeckIdx ? 'active' : ''}`}
            onClick={() => selectDeck(i)}
          >
            {d.is_active && <span className="deck-star">&#9733;</span>}
            {d.name}
          </button>
        ))}
        {decks.length < MAX_DECKS && (
          <button className="deck-selector-new" disabled={saving} onClick={startNewDeck}>
            + New Deck
          </button>
        )}
      </div>

      {/* Split panel */}
      <div className="deck-builder-panels">
        {/* Left: collection browser in pick mode */}
        <div className="deck-builder-left">
          <h3 className="deck-panel-title">Your Collection</h3>
          <CollectionBrowser
            token={token}
            mode="pick"
            excludeIds={deckCardIds}
            onPick={ready && !saving ? addCard : undefined}
          />
        </div>

        {/* Right: current deck */}
        <div className="deck-builder-right">
          <div className="deck-name-row">
            {editingName ? (
              <input
                className="deck-name-input"
                disabled={!ready || saving}
                value={deckName}
                onChange={e => setDeckName(e.target.value)}
                onBlur={() => setEditingName(false)}
                onKeyDown={e => e.key === 'Enter' && setEditingName(false)}
                autoFocus
              />
            ) : (
              <h3 className="deck-panel-title deck-name-editable" onClick={() => { if (ready && !saving) setEditingName(true) }}>
                {deckName} <span className="deck-name-edit-icon">&#9998;</span>
              </h3>
            )}
            <span className="deck-card-count">{deckCards.length}/{MAX_CARDS}</span>
          </div>

          {!ready ? (
            <div className="deck-empty">{error ? 'Editing unavailable.' : 'Loading cards...'}</div>
          ) : deckCards.length === 0 ? (
            <div className="deck-empty">Click [+] on cards to add them to your deck.</div>
          ) : (
            <div className="deck-card-list">
              {deckCards.map((c, i) => (
                <GameCard
                  key={c.site_id}
                  card={c}
                  variant="row"
                  index={i + 1}
                  onRemove={saving ? undefined : () => removeCard(c.site_id)}
                />
              ))}
            </div>
          )}

          {/* Synergies */}
          {synergies === 'failed' ? (
            <div className="deck-error" role="alert">Could not load the synergy preview.</div>
          ) : synergies.length > 0 && (
            <div className="deck-synergies">
              <h4 className="deck-synergy-title">Synergies</h4>
              {synergies.map((s, i) => (
                <div key={i} className="deck-synergy-row">
                  <span className="deck-synergy-label">
                    {s.count}&times; {s.label}
                  </span>
                  <span className="deck-synergy-bonus">{s.bonus}</span>
                </div>
              ))}
            </div>
          )}

          {/* Action buttons */}
          {error && <div className="deck-error">{error}</div>}
          {success && <div className="deck-success">{success}</div>}
          <div className="deck-actions">
            <button className="deck-action-btn save" onClick={saveDeck} disabled={!ready || saving || deckCards.length === 0}>
              {saving ? 'Updating...' : currentDeck ? 'Save Deck' : 'Create Deck'}
            </button>
            {currentDeck && !currentDeck.is_active && (
              <button className="deck-action-btn activate" disabled={!ready || saving} onClick={activateDeck}>
                Set Active
              </button>
            )}
            {currentDeck && (
              <button className="deck-action-btn delete" disabled={!ready || saving} onClick={deleteDeck}>
                Delete
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
