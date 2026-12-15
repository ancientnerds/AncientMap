import { useState, useEffect, useRef, useCallback } from 'react'
import { createPortal } from 'react-dom'
import { config } from '../config'
import { BRAND_NAME, BRAND_TAGLINE, discordCtaUrl } from '../constants/brand'
import { getAuthToken } from '../contexts/authToken'
import { useOffline } from '../contexts/OfflineContext'
import { OfflineStorage, type QueuedContribution } from '../services/OfflineStorage'
import { authHeaders } from '../utils/cardApi'
import SiteForm from './SiteForm'
import type { SiteFormValues } from './SiteForm'

interface ContributeModalProps {
  isOpen: boolean
  onClose: () => void
  onEnableMapPicker: () => void
  isMapPickerActive: boolean
  hoverCoords: [number, number] | null  // [lng, lat] - live coords from hover
  onClearCoords: () => void
  wasMapPickerCancelled: boolean  // True if picker was cancelled (not confirmed)
}

type SubmitStatus = 'idle' | 'submitting' | 'success' | 'queued' | 'error'

// Turnstile global type declaration
declare global {
  interface Window {
    turnstile?: {
      render: (container: HTMLElement | string, options: Record<string, unknown>) => string
      reset: (widgetId: string) => void
      remove: (widgetId: string) => void
    }
  }
}


export default function ContributeModal({
  isOpen,
  onClose,
  onEnableMapPicker,
  isMapPickerActive,
  hoverCoords,
  onClearCoords,
  wasMapPickerCancelled,
}: ContributeModalProps) {
  const { isOffline, setOfflineMode, contributionDrafts, refreshContributions } = useOffline()
  const [connected, setConnected] = useState(() => typeof navigator === 'undefined' || navigator.onLine)
  const offline = isOffline || !connected
  const [formValues, setFormValues] = useState<SiteFormValues | null>(null)
  const [selectedDraft, setSelectedDraft] = useState<QueuedContribution>()
  const [formResetKey, setFormResetKey] = useState(0)
  const [submitStatus, setSubmitStatus] = useState<SubmitStatus>('idle')
  const [errorMessage, setErrorMessage] = useState('')
  const [hasBeenOpened, setHasBeenOpened] = useState(false)
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null)
  const [turnstileKey, setTurnstileKey] = useState(0)
  const [verificationFailed, setVerificationFailed] = useState(false)
  const turnstileRef = useRef<HTMLDivElement>(null)
  const submissionId = useRef<string>()
  const submitting = useRef(false)
  const dirty = useRef(false)
  const wasOpen = useRef(false)
  const finished = submitStatus === 'success' || submitStatus === 'queued'
  const needsVerification = isOpen && hasBeenOpened && !isMapPickerActive && !offline && !finished

  const loadDraft = useCallback((draft?: QueuedContribution) => {
    if (submitting.current) return
    if (dirty.current && !window.confirm('Discard unsaved changes in this form?')) return
    dirty.current = false
    submissionId.current = draft?.id
    setSelectedDraft(draft)
    setFormValues(null)
    setSubmitStatus('idle')
    setErrorMessage('')
    setFormResetKey(k => k + 1)
    onClearCoords()
  }, [onClearCoords])

  useEffect(() => {
    if (isOpen && !wasOpen.current) {
      setHasBeenOpened(true)
      if (finished) loadDraft()
    }
    wasOpen.current = isOpen
  }, [isOpen, finished, loadDraft])

  // The app deliberately keeps offline mode enabled until the user opts back in.
  useEffect(() => {
    if (!isOpen) return
    const update = () => setConnected(navigator.onLine)
    update()
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
    }
  }, [isOpen])

  useEffect(() => {
    setTurnstileToken(null)
    setVerificationFailed(false)
    if (!needsVerification) return
    let widget: string | undefined
    let active = true
    const fail = () => {
      if (!active) return
      setTurnstileToken(null)
      setVerificationFailed(true)
    }
    const init = () => {
      if (!active || !turnstileRef.current || !window.turnstile) return
      try {
        widget = window.turnstile.render(turnstileRef.current, {
          sitekey: config.turnstile.siteKey,
          callback: (token: string) => {
            if (active) {
              setTurnstileToken(token)
              setVerificationFailed(false)
            }
          },
          'error-callback': fail,
          'expired-callback': fail,
        })
      } catch {
        fail()
      }
    }

    let script = document.getElementById('turnstile-script')
    let timeout: ReturnType<typeof setTimeout> | undefined
    const failedLoad = () => {
      script?.remove()
      fail()
    }
    if (window.turnstile) {
      init()
    } else {
      if (!script) {
        const element = document.createElement('script')
        element.id = 'turnstile-script'
        element.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
        element.async = true
        script = document.head.appendChild(element)
      }
      script.addEventListener('load', init)
      script.addEventListener('error', failedLoad)
      timeout = setTimeout(() => { if (!window.turnstile) failedLoad() }, 15000)
    }

    return () => {
      active = false
      clearTimeout(timeout)
      script?.removeEventListener('load', init)
      script?.removeEventListener('error', failedLoad)
      if (widget !== undefined) window.turnstile?.remove(widget)
    }
  }, [needsVerification, formResetKey, turnstileKey])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (submitting.current) return
    if (!formValues?.name.trim()) {
      setErrorMessage('Site name is required.')
      return
    }
    const coords = formValues.validCoords
    if (!coords || !coords.every(Number.isFinite) || Math.abs(coords[0]) > 180 || Math.abs(coords[1]) > 90) {
      setErrorMessage('Enter valid coordinates or choose a location on the globe.')
      return
    }
    if (!offline && !turnstileToken) {
      setErrorMessage('Please complete the verification.')
      return
    }

    submitting.current = true
    setSubmitStatus('submitting')
    setErrorMessage('')
    const fields = {
      name: formValues.name.trim(),
      country: formValues.country.trim(),
      lat: coords[1],
      lon: coords[0],
      siteType: formValues.category,
      description: formValues.description.trim(),
      sourceUrl: formValues.sourceUrl.trim(),
    }

    let draft = selectedDraft
    let sent = false
    try {
      // Keep this ID across network errors, including a lost server response.
      const id = submissionId.current ??= crypto.randomUUID()
      if (offline || draft) {
        draft = await OfflineStorage.queueContribution(id, fields, draft)
        setSelectedDraft(draft)
        dirty.current = false
        await refreshContributions()
      }
      if (offline) {
        setSubmitStatus('queued')
        return
      }

      sent = true
      const response = await fetch(`${config.api.baseUrl}/contributions/`, {
        method: 'POST',
        headers: authHeaders(getAuthToken()),
        body: JSON.stringify({
          submission_id: id,
          name: fields.name,
          lat: fields.lat,
          lon: fields.lon,
          description: fields.description || null,
          country: fields.country || null,
          site_type: fields.siteType || null,
          source_url: fields.sourceUrl || null,
          turnstile_token: turnstileToken,
        }),
      })
      const data = await response.json()
      if (!response.ok || data.success !== true || !data.id || data.submission_id !== id) {
        const detail = data.detail
        const message = typeof detail === 'string' ? detail
          : Array.isArray(detail) ? detail.map((entry: { msg?: string }) => entry.msg).filter(Boolean).join('. ') : ''
        setErrorMessage(message || 'Submission unconfirmed. Verify again to retry.')
        setSubmitStatus('error')
        setTurnstileKey(k => k + 1)
        return
      }

      dirty.current = false
      if (draft) {
        try {
          await OfflineStorage.removeContribution(draft)
        } catch {
          setErrorMessage('The saved copy changed or could not be removed. Check it before submitting again.')
        }
        await refreshContributions()
      }
      setSubmitStatus('success')
    } catch (error) {
      setSubmitStatus('error')
      setErrorMessage(sent ? 'Submission unconfirmed. Check your connection and verify again to retry.'
        : error instanceof Error && error.message.includes('another tab') ? error.message
        : 'Could not save your draft on this device. Your edits are still in this form.')
      if (sent) setTurnstileKey(k => k + 1)
    } finally {
      submitting.current = false
    }
  }

  const handleOverlayClick = (e: React.MouseEvent) => {
    e.stopPropagation()
  }

  // Don't render until first opened (lazy load Turnstile)
  if (!hasBeenOpened) {
    return null
  }

  // Hide when closed or in map picker mode
  const isHidden = !isOpen || isMapPickerActive
  const saved = selectedDraft?.formData
  const busy = submitStatus === 'submitting'

  const modalContent = (
    <div className={`contribute-modal-overlay ${isHidden ? 'hidden' : ''}`} onClick={handleOverlayClick}>
      <div className="contribute-modal">
        <button className="popup-close" onClick={onClose} title="Close">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <line x1="18" y1="6" x2="6" y2="18"></line>
            <line x1="6" y1="6" x2="18" y2="18"></line>
          </svg>
        </button>

        {submitStatus === 'success' ? (
          <div className="contribute-success">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="#4ade80" strokeWidth="2">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path>
              <polyline points="22 4 12 14.01 9 11.01"></polyline>
            </svg>
            <h3>Thank you!</h3>
            <p>Your suggestion was submitted for founder review. Approved sites can appear in the Community map layer.</p>
            {errorMessage && <p role="alert">{errorMessage}</p>}

            <div className="success-socials">
              <p className="socials-invite">Join <span className="brand-name">{BRAND_NAME}</span> - {BRAND_TAGLINE}</p>
              <div className="socials-links">
                <a href={discordCtaUrl('app')} target="_blank" rel="noopener noreferrer" title="Discord">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M20.317 4.37a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.292.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/>
                  </svg>
                </a>
                <a href="https://x.com/AncientNerdsDAO" target="_blank" rel="noopener noreferrer" title="X (Twitter)">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/>
                  </svg>
                </a>
                <a href="https://www.youtube.com/@ancientnerds" target="_blank" rel="noopener noreferrer" title="YouTube">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/>
                  </svg>
                </a>
              </div>
            </div>

            <div className="success-buttons">
              <button className="contribute-another-btn" onClick={() => loadDraft()}>Contribute Another</button>
              <button className="contribute-done-btn" onClick={onClose}>Done</button>
            </div>
          </div>
        ) : submitStatus === 'queued' ? (
          <div className="contribute-success contribute-queued">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="#00b4b4" strokeWidth="2">
              <path d="M12 2v4m0 12v4M4.93 4.93l2.83 2.83m8.48 8.48l2.83 2.83M2 12h4m12 0h4M4.93 19.07l2.83-2.83m8.48-8.48l2.83-2.83"/>
            </svg>
            <h3>Saved on this device</h3>
            <p>Your draft is still waiting to be sent. When online, open Contribute, select your draft, verify and submit.</p>
            <button className="contribute-another-btn" onClick={() => loadDraft(selectedDraft)}>Review saved draft</button>

            <div className="success-buttons">
              <button className="contribute-another-btn" onClick={() => loadDraft()}>Contribute Another</button>
              <button className="contribute-done-btn" onClick={onClose}>Done</button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="contribute-form" autoComplete="off">
            <div className="contribute-header">
              <h2>Contribute a Site</h2>
              <button type="button" className="form-reset-btn" disabled={busy} onClick={() => loadDraft()} title="Reset form">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                  <path d="M3 3v5h5" />
                </svg>
              </button>
            </div>

            {contributionDrafts.length > 0 && (
              <label className="site-form-group">
                Saved on this device ({contributionDrafts.length})
                <select
                  aria-label="Saved contributions"
                  className="site-form-select"
                  disabled={busy}
                  value={selectedDraft?.id ?? ''}
                  onChange={event => loadDraft(contributionDrafts.find(draft => draft.id === event.target.value))}
                >
                  <option value="">New contribution</option>
                  {contributionDrafts.map(draft => (
                    <option key={draft.id} value={draft.id}>
                      {draft.formData.name} · {new Date(draft.createdAt).toLocaleString()}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}
              onChange={() => { dirty.current = true }}>
              <SiteForm
                key={formResetKey}
                initialValues={saved && {
                  ...saved,
                  lat: saved.lat ?? undefined,
                  lon: saved.lon ?? undefined,
                  category: saved.siteType,
                }}
                onChange={setFormValues}
                showMapPicker
                onEnableMapPicker={() => { dirty.current = true; onEnableMapPicker() }}
                externalCoords={!isMapPickerActive && !wasMapPickerCancelled ? hoverCoords : null}
              />
            </fieldset>

            <small>Unsaved edits last until you reload or leave this page.</small>
            {offline ? (
              <>
                <small>Offline mode saves a local draft. Go online to verify and send it.</small>
                {connected && (
                  <button type="button" className="contribute-another-btn" disabled={busy}
                    onClick={() => setOfflineMode(false)}>Go online to submit</button>
                )}
              </>
            ) : (
              <>
                <small>
                  A founder reviews your suggestion before it can appear in the Community map layer.
                  Signed-in submissions count toward achievements.
                </small>
                <div className="turnstile-container">
                  <div ref={turnstileRef} />
                </div>
                {verificationFailed && (
                  <button type="button" className="contribute-another-btn" disabled={busy}
                    onClick={() => setTurnstileKey(k => k + 1)}>Retry verification</button>
                )}
              </>
            )}
            {errorMessage && <div role="alert" className="contribute-error">{errorMessage}</div>}
            <button
              type="submit"
              className="contribute-submit-btn"
              disabled={busy || (!offline && !turnstileToken)}
            >
              {busy ? (offline ? 'Saving…' : 'Submitting…')
                : offline ? (selectedDraft ? 'Update saved draft' : 'Save on this device')
                : 'Submit Contribution'}
            </button>
          </form>
        )}
      </div>
    </div>
  )

  return createPortal(modalContent, document.body)
}
