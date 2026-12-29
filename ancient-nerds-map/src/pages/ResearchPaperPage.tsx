/**
 * ResearchPaperPage — /research/{slug}, one public research paper.
 *
 * Since react-ssr Task 12 the route payload carries the whole paper: the
 * raw paper_summary_kwargs fields (snake_case) plus body_html, the
 * published report rendered by the pipeline's Python-markdown renderer.
 * The FIRST render — the one renderToString and every crawler sees — is
 * therefore the complete paper text with no fetch and no loading flash.
 *
 * Only the TTS audio player stays effect-based (fetching
 * /api/theo/public/{slug}/tts-status and wiring MediaSession): audio is a
 * client-side enhancement and may arrive after mount without changing the
 * server markup — the player button simply appears once status is known.
 */

import { useState, useEffect, useCallback, useRef } from 'react'
import Breadcrumbs from '../components/layout/Breadcrumbs'
import PaperArticle from '../components/theo/PaperArticle'
import { useEvidenceHashScroll } from '../components/theo/useEvidenceHashScroll'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import ThumbsFeedback from '../components/feedback/ThumbsFeedback'
import CommunityCta from '../components/layout/CommunityCta'
import PageHeader from '../components/layout/PageHeader'
import { useIsFounder } from '../hooks/useIsFounder'
import { PageOpen } from '../components/analytics/PageOpen'
import { useRoute } from '../seo/RouteContext'
import { sharePublication } from '../components/news/sharePublication'
import '../styles/theo.css'
import '../styles/story-page.css'

interface TtsStatus {
  has_audio: boolean
  audio_url: string | null
  chars_generated: number | null
  status: string | null
}

export default function ResearchPaperPage() {
  const isFounder = useIsFounder()
  const [ttsStatus, setTtsStatus] = useState<TtsStatus | null>(null)
  // 'starting' lasts from the click until the browser confirms playback: a click then cancels the start.
  const [playback, setPlayback] = useState<'idle' | 'starting' | 'playing'>('idle')
  const canPause = playback !== 'idle'
  const [audioProgress, setAudioProgress] = useState(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const playAttempt = useRef(0)

  // #ev-NN deep links from video descriptions land after the images settle.
  useEvidenceHashScroll()

  const route = useRoute()
  const paper = route?.type === 'research' ? route : null
  const slug = paper?.slug ?? ''
  const title = paper?.title ?? ''

  // Fetch TTS audio status — client-side enhancement, not part of the
  // server markup (the payload carries no audio metadata).
  useEffect(() => {
    if (!slug) return
    fetch(`/api/theo/public/${slug}/tts-status`)
      .then(r => (r.ok ? r.json() : null))
      .then((data: TtsStatus | null) => {
        setTtsStatus(data)
      })
      .catch(() => setTtsStatus(null))
  }, [slug])

  const playNarration = useCallback(async () => {
    if (!ttsStatus?.has_audio || !ttsStatus.audio_url) return
    const attempt = ++playAttempt.current
    setPlayback('starting')
    try {
      if (!audioRef.current) {
        // Create the element only in response to a play action.
        const url = ttsStatus.audio_url.startsWith('http')
          ? ttsStatus.audio_url
          : `${window.location.origin}${ttsStatus.audio_url}`
        const audio = new Audio(url)
        audioRef.current = audio
        const stopped = () => {
          if (audio !== audioRef.current) return
          playAttempt.current++
          setPlayback('idle')
        }
        audio.addEventListener('pause', stopped)
        audio.addEventListener('ended', () => {
          stopped()
          if (audio === audioRef.current) setAudioProgress(0)
        })
        audio.addEventListener('timeupdate', () => {
          if (audio === audioRef.current && audio.duration > 0) {
            setAudioProgress((audio.currentTime / audio.duration) * 100)
          }
        })
      }

      await audioRef.current.play()
      if (attempt === playAttempt.current) setPlayback('playing')
    } catch (error) {
      if (attempt !== playAttempt.current) return
      setPlayback('idle')
      alert(`Narration failed: ${error instanceof Error ? error.message : String(error)}`)
    }
  }, [ttsStatus])

  useEffect(() => () => {
    playAttempt.current++
    const audio = audioRef.current
    audioRef.current = null
    audio?.pause()
  }, [slug])

  // Media controls and the page button must follow the same playback state.
  useEffect(() => {
    if (!ttsStatus?.has_audio || !ttsStatus.audio_url || !title) return
    if (!('mediaSession' in navigator)) return
    const session = navigator.mediaSession!
    session.metadata = new MediaMetadata({
      title,
      artist: 'Ancient Nerds / English Expressive Narrator',
    })
    session.playbackState = playback === 'playing' ? 'playing' : 'none'
    session.setActionHandler('play', playNarration)
    session.setActionHandler('pause', () => audioRef.current?.pause())
    return () => {
      session.setActionHandler('play', null)
      session.setActionHandler('pause', null)
      session.playbackState = 'none'
    }
  }, [ttsStatus, title, playback, playNarration])

  const handleShare = useCallback(() => {
    void sharePublication(title || 'Research Paper', window.location.href)
  }, [title])

  if (!paper) return null

  return (
    <div className="theo-page">
      {/* Der Lesezugriff, nicht der Klick aus der Bibliothek - siehe PageOpen.
          ResearchRoute traegt den Slug, darum ist es hier ein Pfad und die
          Panel-Zeile verlinkt. */}
      <PageOpen event="paper_open" paper={`/research/${slug}`} method="landing" context="paper" />
      <PageHeader currentPage="theo">
        <a href="/research/" className="page-header-title">Research</a>
      </PageHeader>
      <AiNoticeBanner message="Research paper text is AI-generated; images are from cited sources. Always verify claims with original sources." />

      {/* The paper as the page's main content: the paper pages were the one SSR template
          without a <main> (SEO evaluation 2026-10-19, tech-10; the story, site and hub
          pages have theirs). No class: .theo-page is a plain block scroller and no rule
          selects `main` or a child of .theo-page, so the layout does not move. */}
      <main>
        <PaperArticle
          paper={paper}
          lead={
            <Breadcrumbs
              trail={[
                { name: 'Home', path: '/' },
                { name: 'Research', path: '/research/' },
                { name: title },
              ]}
            />
          }
          actions={
            <>
              <button className="theo-report-share" onClick={handleShare} title="Share paper" aria-label="Share paper">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              </button>
              {isFounder && (
                <button
                  className="theo-report-share"
                  onClick={() => window.open(`/research/${slug}/medium`, '_blank')}
                  title="Copy for Medium (founders only)"
                  aria-label="Copy for Medium"
                >
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M13.54 12a6.8 6.8 0 01-6.77 6.82A6.8 6.8 0 010 12a6.8 6.8 0 016.77-6.82A6.8 6.8 0 0113.54 12zM20.96 12c0 3.54-1.51 6.42-3.38 6.42-1.87 0-3.39-2.88-3.39-6.42s1.52-6.42 3.39-6.42 3.38 2.88 3.38 6.42M24 12c0 3.17-.53 5.75-1.19 5.75-.66 0-1.19-2.58-1.19-5.75s.53-5.75 1.19-5.75C23.47 6.25 24 8.83 24 12z"/></svg>
                </button>
              )}
              {ttsStatus?.has_audio && (
                <div className="tts-audio-player">
                  <button
                    className="theo-report-share"
                    onClick={canPause ? () => audioRef.current?.pause() : playNarration}
                    title={canPause ? 'Pause narration' : 'Play narration'}
                    aria-label={canPause ? 'Pause narration' : 'Play narration'}
                    style={{ color: canPause ? 'var(--brand-primary)' : undefined }}
                  >
                    {canPause ? (
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>
                    ) : (
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
                    )}
                  </button>
                  {canPause && audioProgress > 0 && (
                    <div className="tts-progress-bar">
                      <div className="tts-progress-fill" style={{ width: `${audioProgress}%` }} />
                    </div>
                  )}
                </div>
              )}
            </>
          }
        >
          {/* Back to the research library */}
          <div style={{ textAlign: 'center', padding: '32px 0' }}>
            <a href="/research/" style={{ color: 'var(--brand-primary)', fontSize: 13, textDecoration: 'none' }}>
              ← All research papers
            </a>
          </div>
          <ThumbsFeedback
            prompt="paper_end"
            target={slug}
            question="Was this paper useful?"
            placeholder="What was missing or wrong?"
            extra={{ paper: slug }}
          />
          <CommunityCta />
        </PaperArticle>
      </main>
    </div>
  )
}
