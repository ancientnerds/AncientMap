import { useState } from 'react'

export interface ReviewedSource {
  kind: 'register' | 'scholarly' | 'other'
  url: string
  locator: string
  origin_id: string
}

type Kind = ReviewedSource['kind']
type Save = (sources: ReviewedSource[]) => Promise<string | null>
type Entry = Omit<ReviewedSource, 'kind'>
/** What a founder typed and nobody saved yet. */
export interface SourceDraft { kind: Kind; entries: [Entry, Entry] }

const empty: Entry = { url: '', locator: '', origin_id: '' }
const EMPTY_DRAFT: SourceDraft = { kind: 'register', entries: [empty, empty] }
const kinds = { register: 'Heritage register', scholarly: 'Scholarly publication', other: 'Other source' }

// The same paper with two page anchors, protocols or trailing slashes is one reference.
function citationKey(value: string) {
  try {
    const url = new URL(value)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return ''
    return url.hostname + url.pathname.replace(/\/+$/, '') + url.search
  } catch {
    return ''
  }
}

function CitationForm({ onSave, replacing, draft, onDraft }: {
  onSave: Save; replacing: boolean; draft?: SourceDraft; onDraft: (draft: SourceDraft) => void
}) {
  const [typed, setTyped] = useState(draft ?? EMPTY_DRAFT)
  const { kind, entries } = typed
  const [confirmed, setConfirmed] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const pair = kind === 'other'
  const sources = entries.slice(0, pair ? 2 : 1).map(entry => ({
    kind, url: entry.url.trim(), locator: entry.locator.trim(), origin_id: entry.origin_id.trim(),
  }))
  const complete = sources.every(source => source.url && source.locator && source.origin_id)
  const badLink = sources.some(source => source.url && !citationKey(source.url))
  const duplicate = pair && complete && (
    sources[0].origin_id.toLowerCase() === sources[1].origin_id.toLowerCase() ||
    citationKey(sources[0].url) === citationKey(sources[1].url)
  )
  const ready = complete && !badLink && !duplicate && confirmed && !pending

  function edit(next: SourceDraft) {
    setConfirmed(false)
    setError('')
    setTyped(next)
    onDraft(next)
  }

  return (
    <form autoComplete="off" onSubmit={async e => {
      e.preventDefault()
      if (!ready) return
      setPending(true)
      setError((await onSave(sources)) || '')
      setPending(false)
    }}>
      <label className="radar-modal-label">Evidence standard
        <select className="radar-modal-input" name="kind" value={kind} disabled={pending}
          onChange={e => edit({ kind: e.target.value as Kind, entries })}>
          <option value="register">One heritage register entry</option>
          <option value="scholarly">One scholarly publication</option>
          <option value="other">Two independent sources</option>
        </select>
      </label>
      {pair && <p>Two copies of the same original publication count as one source.</p>}
      {sources.map((_, i) => (
        <fieldset key={i} disabled={pending}>
          {pair && <legend>Source {i + 1}</legend>}
          {([
            ['url', 'Source URL', 'https://…', 2083],
            ['locator', 'Exact location', 'Page, entry or section', 500],
            ['origin_id', 'Original publication ID', 'DOI, register ID or title', 300],
          ] as const).map(([field, label, placeholder, limit]) => (
            <label key={field} className="radar-modal-label">{label}
              <input className="radar-modal-input" required type={field === 'url' ? 'url' : 'text'}
                name={field + i} placeholder={placeholder} maxLength={limit} value={entries[i][field]}
                onChange={e => {
                  const changed: SourceDraft['entries'] = [...entries]
                  changed[i] = { ...entries[i], [field]: e.target.value }
                  edit({ kind, entries: changed })
                }} />
            </label>
          ))}
        </fieldset>
      ))}
      {badLink ? <p className="radar-modal-error">Use a web link without embedded credentials.</p>
        : duplicate && <p className="radar-modal-error">Use distinct links and publication IDs.</p>}
      {replacing && <p>Saving replaces the references for this version.</p>}
      <label className="rd-citation-confirm">
        <input type="checkbox" checked={confirmed} disabled={pending} onChange={e => setConfirmed(e.target.checked)} />
        I verified the site’s identity and the reliability{pair ? ' and independence of both sources' : ' of this source'}.
        I understand this enables automatic review and the site may be published if all checks pass.
      </label>
      {error && <div role="alert" className="radar-modal-error">{error}</div>}
      <button type="submit" className="lyra-promote-btn" disabled={!ready}>
        {pending ? 'Saving…' : 'Save reviewed sources'}
      </button>
    </form>
  )
}

export default function RadarSourceReview({ existing, draft, onDraft, onSave }: {
  existing: ReviewedSource[]
  /** Typed for this candidate earlier. Read when the form is mounted anew, which also opens it. */
  draft?: SourceDraft
  onDraft: (draft: SourceDraft) => void
  onSave?: Save
}) {
  // From then on the reader opens and closes it.
  const [open] = useState(!!onSave && !!draft)
  if (!onSave && !existing.length) return null
  return (
    <details className="rd-source-review" open={open}>
      <summary>{onSave ? 'Review sources' : 'Previously reviewed sources'}</summary>
      {existing.length > 0 && (
        <ul>
          {existing.map((source, i) => (
            <li key={i}>
              {kinds[source.kind]} · {citationKey(source.url)
                ? <a href={source.url} target="_blank" rel="noopener noreferrer">{source.origin_id}</a>
                : source.origin_id} · {source.locator}
            </li>
          ))}
        </ul>
      )}
      {onSave && <CitationForm onSave={onSave} replacing={existing.length > 0} draft={draft} onDraft={onDraft} />}
    </details>
  )
}
