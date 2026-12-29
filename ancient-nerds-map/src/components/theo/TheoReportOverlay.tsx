/**
 * TheoReportOverlay — Full-screen report viewer for completed research.
 * Renders the full paper with clickable citation links, formatted references,
 * inline source images with attribution, and quality audit results.
 * Owners can enter the per-section approval editor to review, edit, and
 * publish each block of the paper.
 */

import { useState, useMemo, useCallback, useEffect, useRef, lazy, Suspense } from 'react'
import { createPortal } from 'react-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import QualityBadge, { type QualityScore } from './QualityBadge'
import { splitIntoImageSegments } from './galleryParser'
import TheoPaperBody from './TheoPaperBody'
import { paperUrlTransform } from './wordpadMarkdown'
import ImageLightbox, { type LightboxImage } from '../ImageLightbox'
import { inferSourceType } from '../../utils/sourceType'
import { apiDate } from '../../utils/formatters'
import { copyText } from '../../utils/copyText'
import { useAuth } from '../../contexts/AuthContext'

const TheoWordpadEditor = lazy(() => import('./TheoWordpadEditor'))

interface ResearchResult {
  report: string
  sites_found: number
  tools_used: number
  total_tokens: number
  duration_ms: number
  quality_score?: QualityScore | null
  edited_at?: string | null
  approved_by?: string | null
  approved_at?: string | null
}

interface PipelineEntry {
  stage?: string
  status?: string
  duration_ms?: number
}

interface TheoReportOverlayProps {
  question: string
  result: ResearchResult
  pipelineTrace: PipelineEntry[] | null
  durationMs: number | null
  sitesFound: number
  toolsUsed: number
  onClose: () => void
  isOwner?: boolean
  requestId?: string
  initialEditing?: boolean
  /** Published, so the server refuses edits. Withdraw the paper first. */
  isPublic?: boolean
  /** Slug of the public paper page, the address to share. */
  publicSlug?: string
  /** The editor changed the stored report. `result` still holds the former one. */
  onReportChange?: (report: string) => void
}

// ---------------------------------------------------------------------------
// Citation enrichment — same pattern as ArticlesPage
// ---------------------------------------------------------------------------

/** Parse the References section and return a map of [N] → URL. */
function parseReferenceCitations(content: string): Map<number, string> {
  const cites = new Map<number, string>()
  // Research papers use "## References" with format: [N] Title — URL (accessed ...)
  const refsIdx = content.search(/^## References/m)
  if (refsIdx === -1) return cites
  const refsList = content.slice(refsIdx)
  // Match: [N] ... — https://... or [N] ... https://...
  const pattern = /^\[(\d+)\].*?(https?:\/\/\S+)/gm
  let m: RegExpExecArray | null
  while ((m = pattern.exec(refsList)) !== null) {
    cites.set(parseInt(m[1], 10), m[2].replace(/[)\]>,;]+$/, ''))
  }
  return cites
}

/** Fix inline ## headings — ensure they're on their own line with a blank line before. */
function fixHeadings(content: string): string {
  // Strip trailing --- from paragraphs. The paragraphs around a divider stay apart.
  content = content.replace(/\s*---\s*$/gm, '\n\n')
  // Ensure ## headings have a blank line before them. A ### heading is none.
  content = content.replace(/([^\n#])\s*(## )/g, '$1\n\n$2')
  return content
}

/** Convert [N] in body text to clickable markdown links. */
function enrichCitations(content: string, cites: Map<number, string>): string {
  // Don't touch the References section itself
  const refsIdx = content.search(/^## References/m)
  if (refsIdx === -1) {
    return replaceInBody(content, cites)
  }
  const body = content.slice(0, refsIdx)
  const refs = content.slice(refsIdx)
  return replaceInBody(body, cites) + refs
}

function replaceInBody(body: string, cites: Map<number, string>): string {
  // Normalize multi-citations: [6, 7] → [6] [7]
  body = body.replace(/\[(\d+)(?:\s*,\s*(\d+))+\]/g, (match) => {
    const nums = match.match(/\d+/g) || []
    return nums.map(n => `[${n}]`).join(' ')
  })
  body = body.replace(/\](\[)/g, '] [')
  // Replace [N] with links — use ［N］ to avoid markdown re-parsing
  return body.replace(/(?<!\[)\[(\d+)\](?!\()/g, (_match, numStr) => {
    const num = parseInt(numStr, 10)
    const url = cites.get(num)
    if (url) {
      return `[［${num}］](${url})`
    }
    return `[［${num}］](#references)`
  })
}

// Gallery segmentation lives in ./galleryParser so the public page and the
// live overlay stay in sync on how images cluster into slideshows.

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function TheoReportOverlay({
  question,
  result,
  pipelineTrace,
  onClose,
  isOwner,
  requestId,
  initialEditing,
  isPublic = false,
  publicSlug,
  onReportChange,
}: TheoReportOverlayProps) {
  const { token } = useAuth()
  const editedAt = result.edited_at ? apiDate(result.edited_at) : null
  const [logError, setLogError] = useState(false)
  const [showTrace, setShowTrace] = useState(false)
  const [showReferences, setShowReferences] = useState(true)
  const [editing, setEditing] = useState(!isPublic && (initialEditing ?? false))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<{ over: ResearchResult; report: string } | null>(null)
  const [lightboxIndex, setLightboxIndex] = useState<number | null>(null)
  const bodyRef = useRef<HTMLDivElement>(null)

  // Escape key to close (not while editing)
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (editing) return
        onClose()
      }
    }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose, editing])

  const handleBackdropClick = useCallback((e: React.MouseEvent) => {
    if (editing) return
    if (e.target === e.currentTarget) onClose()
  }, [onClose, editing])

  const handleDiscardEdit = useCallback(() => {
    setEditing(false)
  }, [])

  // What the editor saved replaces the loaded report until the parent loads a new result.
  const report = saved?.over === result ? saved.report : result.report
  const handleReportChange = useCallback((stored: string) => {
    if (stored === report) return
    setSaved({ over: result, report: stored })
    onReportChange?.(stored)
  }, [report, result, onReportChange])

  // Fix headings + enrich citations
  const fixedReport = useMemo(() => fixHeadings(report), [report])
  const refCites = useMemo(() => parseReferenceCitations(fixedReport), [fixedReport])
  const enrichedReport = useMemo(() => enrichCitations(fixedReport, refCites), [fixedReport, refCites])
  // Split the markdown at `## References` so the references block can render
  // as its own dedicated section below the quality audit instead of being
  // buried 80% of the way down the prose body.
  const { bodyOnly, referencesBlock } = useMemo(() => {
    const idx = enrichedReport.search(/^## References/m)
    if (idx === -1) return { bodyOnly: enrichedReport, referencesBlock: '' }
    return {
      bodyOnly: enrichedReport.slice(0, idx).trimEnd(),
      referencesBlock: enrichedReport.slice(idx),
    }
  }, [enrichedReport])
  const { reportSegments, lightboxImages, figureStartIndex } = useMemo(() => {
    const segments = splitIntoImageSegments(bodyOnly)
    const images: LightboxImage[] = []
    const startIndex = new Map<string, number>()
    segments.forEach((seg, segIdx) => {
      if (seg.kind === 'figure') {
        startIndex.set(`f-${segIdx}`, images.length)
        images.push({
          src: seg.figure.src,
          title: seg.figure.title,
          sourceUrl: seg.figure.sourceUrl || undefined,
          sourceType: inferSourceType(seg.figure.sourceUrl),
        })
      } else if (seg.kind === 'mosaic') {
        startIndex.set(`m-${segIdx}`, images.length)
        for (const fig of seg.figures) {
          images.push({
            src: fig.src,
            title: fig.title,
            sourceUrl: fig.sourceUrl || undefined,
            sourceType: inferSourceType(fig.sourceUrl),
          })
        }
      }
    })
    return { reportSegments: segments, lightboxImages: images, figureStartIndex: startIndex }
  }, [bodyOnly])

  const mdComponents = useMemo(() => ({
    a: ({ href, children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => {
      // Handle site: links — open in new tab to site page
      if (href?.startsWith('site:')) {
        const siteId = href.slice(5)
        return (
          <a
            {...props}
            href={`/site.html?id=${siteId}`}
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: 'var(--accent-secondary)' }}
          >
            {children}
          </a>
        )
      }
      // Handle youtube: links
      if (href?.startsWith('lyra-video:') || href?.startsWith('youtube:')) {
        const videoId = href.includes(':') ? href.split(':')[1] : href
        return (
          <a
            {...props}
            href={`https://youtube.com/watch?v=${videoId}`}
            target="_blank"
            rel="noopener noreferrer"
          >
            {children}
          </a>
        )
      }
      // Citation links — render as superscript. Their text is the number alone;
      // a title or an address may contain one too.
      const text = String(children).trim()
      const numMatch = text.match(/^[［\[]*(\d+)[］\]]*$/)
      if (numMatch && (href === '#references' || refCites.has(parseInt(numMatch[1], 10)))) {
        const num = parseInt(numMatch[1], 10)
        return (
          <a
            {...props}
            href={href}
            target={href === '#references' ? undefined : '_blank'}
            rel={href === '#references' ? undefined : 'noopener noreferrer'}
            className="theo-citation-link"
          >
            [{num}]
          </a>
        )
      }
      return <a {...props} href={href} target="_blank" rel="noopener noreferrer">{children}</a>
    },
    img: ({ src, alt }: React.ImgHTMLAttributes<HTMLImageElement>) => {
      // Strip gallery:ID|verified:..| prefix from alt if it slipped through
      // (e.g. legacy papers or isolated images that didn't match the grouping
      // regex). Leave the real title.
      let cleanAlt = alt || ''
      const stripped = cleanAlt.match(/^gallery:[^|]+\|(?:verified:(?:yes|no)\|)?(.*)$/)
      if (stripped) cleanAlt = stripped[1]
      return (
        <figure className="theo-source-image">
          <img src={src} alt={cleanAlt} loading="lazy" />
          {cleanAlt && <figcaption>{cleanAlt}</figcaption>}
        </figure>
      )
    },
    h2: ({ children }: React.HTMLAttributes<HTMLHeadingElement>) => {
      const text = String(children)
      const id = text.toLowerCase().replace(/[^\w\s-]/g, '').replace(/[\s]+/g, '-')
      return <h2 id={id}>{children}</h2>
    },
    // Style italic lines after images as attribution
    em: ({ children }: React.HTMLAttributes<HTMLElement>) => {
      const text = String(children)
      // Attribution lines: "Author, Wikimedia Commons, CC BY-SA 4.0" or "Metropolitan Museum..."
      if (text.includes('Wikimedia Commons') || text.includes('Metropolitan Museum') || text.includes('Public Domain') || text.includes('CC BY')) {
        return <span className="theo-image-attribution">{children}</span>
      }
      return <em>{children}</em>
    },
  }), [refCites])

  const doneStages = pipelineTrace?.filter(e => e.status === 'done' && e.stage) ?? []
  const readingMinutes = Math.ceil(report.split(/\s+/).length / 200)

  // Extract paper title from first # heading
  const paperTitle = useMemo(() => {
    const match = report.match(/^#\s+(.+)$/m)
    return match ? match[1].trim() : null
  }, [report])

  return (
    <div className="theo-overlay" onClick={handleBackdropClick}>
      <div className="theo-overlay-inner" onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="theo-report-header">
          <img src="/images/theo.png" alt="Theo" className="theo-avatar" style={{ width: 48, height: 48 }} />
          <div className="theo-report-header-text">
            <div className="theo-report-question" title={question}>
              {paperTitle || (question.length > 120 ? question.slice(0, 120) + '...' : question)}
              <button
                className="theo-copy-question"
                onClick={() => void copyText(question)}
                title="Copy full prompt"
                aria-label="Copy full prompt"
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              </button>
            </div>
            <div className="theo-report-meta-row">
              <QualityBadge qualityScore={result.quality_score} />
              <span className="theo-badge" style={{ border: '1px solid var(--border-default)', color: 'var(--text-dimmed)' }}>
                {readingMinutes} min read
              </span>
              {editedAt && (
                <span className="theo-badge" style={{ border: '1px solid var(--border-default)', color: 'var(--text-dimmed)' }} title={editedAt.toLocaleString()}>
                  edited {editedAt.toLocaleDateString()}
                </span>
              )}
              <button
                className="theo-report-share"
                onClick={() => void copyText(publicSlug ? `${window.location.origin}/research/${publicSlug}` : window.location.href)}
                title="Copy link"
                aria-label="Copy link"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              </button>
            </div>
          </div>

          {/* Edit button — owner of an unpublished paper only, and only when not already editing
              (the rest of the body switches to the editor when `editing` is
              true; offering "Edit" again would be confusing). */}
          {isOwner && !isPublic && !editing && (
            <button
              className="theo-edit-btn"
              onClick={() => setEditing(true)}
              title="Edit paper"
              aria-label="Edit paper"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/>
                <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>
              </svg>
            </button>
          )}

          <button className="theo-report-close" onClick={onClose} disabled={saving} aria-label="Close report">
            ✕
          </button>
        </div>

        {/* Report Body — approval editor (owner) or reader */}
        {editing && requestId ? (
          <Suspense fallback={<div className="theo-report-body" style={{ padding: 20, color: 'var(--text-dimmed)' }}>Loading WordPad editor...</div>}>
            <TheoWordpadEditor
              requestId={requestId}
              mdComponents={mdComponents}
              onDiscard={handleDiscardEdit}
              onReportChange={handleReportChange}
              onBusyChange={setSaving}
            />
          </Suspense>
        ) : (
          <TheoPaperBody
            ref={bodyRef}
            segments={reportSegments}
            mdComponents={mdComponents}
            figureStartIndex={figureStartIndex}
            onImageClick={setLightboxIndex}
            className="theo-report-body theo-md-body"
          />
        )}

        {/* References (collapsible) — sits before the Pipeline trace.
            Default-expanded because references are what most people
            scroll down to verify. */}
        {!editing && referencesBlock && (
          <>
            <button
              className="theo-trace-toggle"
              onClick={() => setShowReferences(!showReferences)}
            >
              {showReferences ? '▾' : '▸'} References ({refCites.size})
            </button>
            {showReferences && (
              <div className="theo-references-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents} urlTransform={paperUrlTransform}>
                  {referencesBlock}
                </ReactMarkdown>
              </div>
            )}
          </>
        )}

        {/* Pipeline Trace (collapsible) — hidden during editing */}
        {!editing && doneStages.length > 0 && (
          <>
            <button
              className="theo-trace-toggle"
              onClick={() => setShowTrace(!showTrace)}
            >
              {showTrace ? '▾' : '▸'} Pipeline trace ({doneStages.length} stages)
            </button>
            {showTrace && (
              <div className="theo-trace-body">
                {doneStages.map((entry, i) => (
                  <div key={i} className="theo-trace-entry">
                    <span className="theo-trace-stage">{entry.stage}</span>
                    <span className="theo-trace-dur">
                      {entry.duration_ms != null ? `${entry.duration_ms}ms` : ''}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {/* Debug Log Download */}
        {logError && <div role="alert">Debug log unavailable. Try again.</div>}
        {!editing && isOwner && requestId && (
          <button
            className="theo-trace-toggle"
            onClick={async () => {
              setLogError(false)
              try {
                const resp = await fetch(`/api/theo/research/${requestId}/log?format=md`, {
                  headers: token ? { Authorization: `Bearer ${token}` } : {},
                })
                if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
                const text = await resp.text()
                const blob = new Blob([text], { type: 'text/markdown' })
                const url = URL.createObjectURL(blob)
                const a = document.createElement('a')
                a.href = url
                a.download = `debug-log-${requestId.slice(0, 8)}.md`
                a.click()
                URL.revokeObjectURL(url)
              } catch { setLogError(true) }
            }}
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            Download debug log
          </button>
        )}
      </div>
      {lightboxIndex !== null && lightboxImages.length > 0 && createPortal(
        <ImageLightbox
          images={lightboxImages}
          currentIndex={Math.min(lightboxIndex, lightboxImages.length - 1)}
          onClose={() => setLightboxIndex(null)}
          onNavigate={setLightboxIndex}
        />,
        document.body,
      )}
    </div>
  )
}
