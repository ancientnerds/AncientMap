/**
 * WordpadBlock — one block of the WordPad paper review surface.
 *
 * Text kinds (paragraph, heading, list, blockquote) get an inline TipTap
 * editor — click anywhere in the text to edit, type, use the toolbar. On
 * blur, if the text was changed, PATCH state='edited' and trust the server
 * response as the new source of truth.
 *
 * Figures, mosaics, and hero render as static JSX (no editor — caption edits
 * deferred to V2). Tables, code, html, and hr render read-only via
 * ReactMarkdown.
 *
 * Every block has an action row at the END of the block: [Approve] [Edit]
 * [Reject] for text kinds, [Approve] [Reject] for everything else. The Edit
 * button just focuses the paragraph's editor — the actual typing happens
 * inline, not in a modal.
 */

import { useEffect, useRef, useState, useCallback, useMemo } from 'react'
import { useEditor, EditorContent, type Editor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import Link from '@tiptap/extension-link'
import Image from '@tiptap/extension-image'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { markdownToHtml, htmlToMarkdown, isDirty, paperUrlTransform, PAPER_LINK } from './wordpadMarkdown'
import { useAuth } from '../../contexts/AuthContext'

// Must mirror backend `api/services/theo_blocks.py::Block` + hero shape.
export interface Figure {
  src: string
  title: string
  caption: string
  sourceUrl: string
}

export interface HeroPayload {
  src: string
  caption: string
  sourceUrl: string
  title: string
}

export interface Block {
  block_id: string
  content_hash: string
  position: { segment_idx: number; block_idx: number }
  kind:
    | 'heading'
    | 'paragraph'
    | 'list'
    | 'blockquote'
    | 'table'
    | 'code'
    | 'hr'
    | 'html'
    | 'figure'
    | 'mosaic'
    | 'hero'
  content: string
  figures?: Figure[]
  hero?: HeroPayload
  state: 'pending' | 'approved' | 'rejected' | 'edited'
  decided_by?: string | null
  decided_at?: string | null
  edited_content?: string | null
}

export interface BlockListResponse {
  version: number
  blocks: Block[]
}

const TEXT_KINDS: Block['kind'][] = ['paragraph', 'heading', 'list', 'blockquote']
const MEDIA_KINDS: Block['kind'][] = ['figure', 'mosaic', 'hero']

type DecisionState = 'approved' | 'rejected' | 'edited'

/** What a block still has to store. A failed request leaves its text or decision unsaved. */
export type UnsavedWork = 'edited' | 'saving' | 'failed'

// Only what wordpadMarkdown can store. Anything else would vanish with the save.
const EDITOR_EXTENSIONS = [
  StarterKit.configure({
    heading: { levels: [1, 2, 3] },
    link: false,
    code: false,
    codeBlock: false,
    strike: false,
    underline: false,
    orderedList: false,
    horizontalRule: false,
  }),
  Link.configure({
    openOnClick: false,
    autolink: false,
    isAllowedUri: (url, { defaultValidate }) => PAPER_LINK.test(url) || defaultValidate(url),
    HTMLAttributes: { target: '_blank', rel: 'noopener noreferrer' },
  }),
  Image.configure({
    inline: false,
    allowBase64: false,
    HTMLAttributes: { loading: 'lazy', class: 'theo-wordpad-inline-img' },
  }),
]

interface WordpadBlockProps {
  block: Block
  version: number
  requestId: string
  mdComponents: Components
  onFocusEditor: (editor: Editor | null) => void
  onResponse: (resp: BlockListResponse) => void
  onImageClick: (idx: number) => void
  lightboxStart: number
  /** Another block or the publication is in progress. Its answer replaces the block list. */
  locked?: boolean
  onUnsavedWork?: (blockId: string, work: UnsavedWork | null) => void
}

/**
 * Shared PATCH helper hook. Returns `{patch, saving, error, clearError, edits}`;
 * `edits` counts the stored edits.
 */
function usePatch(block: Block, version: number, requestId: string, onResponse: (r: BlockListResponse) => void) {
  const { token } = useAuth()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [edits, setEdits] = useState(0)

  const patch = useCallback(
    async (state: DecisionState, content?: string) => {
      setSaving(true)
      setError(null)
      try {
        if (!token) throw new Error('Sign in to save changes.')
        const resp = await fetch(`/api/theo/research/${requestId}/section`, {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            block_id: block.block_id,
            state,
            expected_version: version,
            content,
          }),
        })
        if (!resp.ok) {
          const detail = await resp.text().catch(() => '')
          throw new Error(`HTTP ${resp.status}: ${detail.slice(0, 120)}`)
        }
        const data: BlockListResponse = await resp.json()
        onResponse(data)
        if (state === 'edited') setEdits(n => n + 1)
      } catch (e) {
        setError(e instanceof Error ? e.message : 'save failed')
      } finally {
        setSaving(false)
      }
    },
    [block.block_id, requestId, version, onResponse, token],
  )

  const clearError = useCallback(() => setError(null), [])
  return { patch, saving, error, clearError, edits }
}

/** Tell the editor about unsaved work, until it is stored or the block is gone. */
function useUnsavedWork(blockId: string, work: UnsavedWork | null, report: WordpadBlockProps['onUnsavedWork']) {
  useEffect(() => {
    if (!report || !work) return
    report(blockId, work)
    return () => report(blockId, null)
  }, [blockId, work, report])
}

/**
 * Top-level dispatcher. Picks the right inner component for this block's
 * kind so the `useEditor` hook only fires for text blocks (React hooks rules
 * require unconditional hook calls per component).
 */
export default function WordpadBlock(props: WordpadBlockProps) {
  const { block } = props
  if (TEXT_KINDS.includes(block.kind)) {
    return <TextBlock {...props} />
  }
  return <StaticBlock {...props} />
}

// ---------------------------------------------------------------------------
// Text blocks — inline TipTap editor + footer with approve/edit/reject
// ---------------------------------------------------------------------------

function TextBlock({
  block,
  version,
  requestId,
  onFocusEditor,
  onResponse,
  locked = false,
  onUnsavedWork,
}: WordpadBlockProps) {
  const { patch, saving, error, clearError, edits } = usePatch(block, version, requestId, onResponse)
  const [dirty, setDirty] = useState(false)
  useUnsavedWork(block.block_id, saving ? 'saving' : error ? 'failed' : dirty ? 'edited' : null, onUnsavedWork)

  // What the editor made of the loaded text, so that only real changes count.
  const loadedHtmlRef = useRef('')
  // Latest value of `patch` for the TipTap callbacks (whose closure captures
  // its first-render version otherwise, since deps change recreates the
  // editor — which we don't want to do on every patch change).
  const patchRef = useRef(patch)
  useEffect(() => {
    patchRef.current = patch
  }, [patch])

  const initialHtml = useMemo(() => markdownToHtml(block.content), [block.content])

  const editor = useEditor(
    {
      extensions: EDITOR_EXTENSIONS,
      content: initialHtml,
      immediatelyRender: false,
      onUpdate: ({ editor, transaction }) => {
        if (!transaction.docChanged) return // only locked or unlocked
        const changed = isDirty(editor.getHTML(), loadedHtmlRef.current)
        setDirty(changed)
        // An undone edit leaves nothing to save again.
        if (!changed) clearError()
      },
      onFocus: ({ editor }) => {
        onFocusEditor(editor)
      },
      onBlur: ({ editor }) => {
        if (isDirty(editor.getHTML(), loadedHtmlRef.current)) {
          patchRef.current('edited', htmlToMarkdown(editor.getHTML()))
        }
      },
    },
    // The id is a hash of the text: changed text arrives as a new block. An edit can
    // also leave the stored text as it was (citations are renumbered). A new editor
    // then shows what is stored.
    [block.block_id, edits],
  )

  useEffect(() => {
    if (!editor) return
    loadedHtmlRef.current = editor.getHTML()
    setDirty(false)
  }, [editor])

  // The answer to a save replaces the block list. Text typed meanwhile, here or
  // in another block, would be lost with the replaced editor.
  useEffect(() => {
    editor?.setEditable(!locked && !saving)
  }, [editor, locked, saving])

  const stateClass = dirty ? 'edited' : block.state
  const blockClass = `theo-wordpad-block theo-wordpad-block--${stateClass}`

  // After a failed decision the stored one can be confirmed again.
  const approveDisabled = locked || saving || dirty || (block.state === 'approved' && !error)
  const rejectDisabled = locked || saving || dirty || (block.state === 'rejected' && !error)
  const tooltip = dirty ? 'Click outside the paragraph to save edits first' : undefined

  const focusEditor = () => editor?.chain().focus('end').run()

  return (
    <div className={blockClass}>
      <div className="theo-wordpad-block-content">
        <div className="theo-editor-content theo-md-body">
          {editor && <EditorContent editor={editor} />}
        </div>
        {error && <div className="theo-wordpad-block-error">{error}</div>}
      </div>
      <BlockFooter
        dirty={dirty}
        state={block.state}
        approveDisabled={approveDisabled}
        rejectDisabled={rejectDisabled}
        editDisabled={locked || saving}
        tooltip={tooltip}
        onApprove={() => patch('approved')}
        onReject={() => patch('rejected')}
        onEdit={focusEditor}
      />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Static blocks — figures / mosaics / hero / tables / code / html / hr
// ---------------------------------------------------------------------------

function StaticBlock({
  block,
  version,
  requestId,
  mdComponents,
  onResponse,
  onImageClick,
  lightboxStart,
  locked = false,
  onUnsavedWork,
}: WordpadBlockProps) {
  const { patch, saving, error } = usePatch(block, version, requestId, onResponse)
  useUnsavedWork(block.block_id, saving ? 'saving' : error ? 'failed' : null, onUnsavedWork)
  const isMedia = MEDIA_KINDS.includes(block.kind)

  const blockClass = `theo-wordpad-block theo-wordpad-block--${block.state}`
  const approveDisabled = locked || saving || (block.state === 'approved' && !error)
  const rejectDisabled = locked || saving || (block.state === 'rejected' && !error)

  return (
    <div className={blockClass}>
      <div className="theo-wordpad-block-content">
        {isMedia ? (
          <MediaView block={block} onImageClick={onImageClick} lightboxStart={lightboxStart} />
        ) : (
          <div className="theo-md-body">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents} urlTransform={paperUrlTransform}>
              {block.content}
            </ReactMarkdown>
          </div>
        )}
        {error && <div className="theo-wordpad-block-error">{error}</div>}
      </div>
      <BlockFooter
        dirty={false}
        state={block.state}
        approveDisabled={approveDisabled}
        rejectDisabled={rejectDisabled}
        onApprove={() => patch('approved')}
        onReject={() => patch('rejected')}
        // No onEdit for static blocks — media/tables/code can't be inline-edited in V1
      />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Footer row at the end of each block — approve / edit / reject
// ---------------------------------------------------------------------------

function BlockFooter({
  dirty,
  state,
  approveDisabled,
  rejectDisabled,
  editDisabled,
  tooltip,
  onApprove,
  onReject,
  onEdit,
}: {
  dirty: boolean
  state: Block['state']
  approveDisabled: boolean
  rejectDisabled: boolean
  editDisabled?: boolean
  tooltip?: string
  onApprove: () => void
  onReject: () => void
  onEdit?: () => void
}) {
  const showEditedChip = dirty || state === 'edited'
  return (
    <div className="theo-wordpad-block-footer">
      {showEditedChip && (
        <span className="theo-wordpad-edited-chip" title="Edited">
          ✎ edited
        </span>
      )}
      {state === 'approved' && !dirty && (
        <span className="theo-wordpad-state-chip theo-wordpad-state-chip--approved">✓ approved</span>
      )}
      {state === 'rejected' && !dirty && (
        <span className="theo-wordpad-state-chip theo-wordpad-state-chip--rejected">✗ rejected</span>
      )}
      <div className="theo-wordpad-footer-spacer" />
      <button
        type="button"
        className={`theo-wordpad-footer-btn approve ${state === 'approved' ? 'active' : ''}`}
        onClick={onApprove}
        disabled={approveDisabled}
        title={tooltip ?? 'Approve'}
      >
        ✓ Approve
      </button>
      {onEdit && (
        <button
          type="button"
          className="theo-wordpad-footer-btn edit"
          onClick={onEdit}
          disabled={editDisabled}
          title="Edit paragraph (focus cursor)"
        >
          ✎ Edit
        </button>
      )}
      <button
        type="button"
        className={`theo-wordpad-footer-btn reject ${state === 'rejected' ? 'active' : ''}`}
        onClick={onReject}
        disabled={rejectDisabled}
        title={tooltip ?? 'Reject'}
      >
        ✗ Reject
      </button>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Media view — figures / mosaics / hero
// ---------------------------------------------------------------------------

function MediaView({
  block,
  onImageClick,
  lightboxStart,
}: {
  block: Block
  onImageClick: (idx: number) => void
  lightboxStart: number
}) {
  if (block.kind === 'hero' && block.hero) {
    return (
      <figure className="theo-inline-figure">
        <img
          src={block.hero.src}
          alt={block.hero.title || 'Hero image'}
          loading="lazy"
          onClick={() => onImageClick(lightboxStart)}
        />
        {block.hero.caption && (
          <figcaption>
            {block.hero.sourceUrl ? (
              <a href={block.hero.sourceUrl} target="_blank" rel="noopener noreferrer">
                <em>{block.hero.caption}</em>
              </a>
            ) : (
              <em>{block.hero.caption}</em>
            )}
          </figcaption>
        )}
      </figure>
    )
  }

  if (block.kind === 'figure' && block.figures && block.figures.length > 0) {
    const f = block.figures[0]
    return (
      <figure className="theo-inline-figure">
        <img src={f.src} alt={f.title || ''} loading="lazy" onClick={() => onImageClick(lightboxStart)} />
        {f.caption && (
          <figcaption>
            {f.sourceUrl ? (
              <a href={f.sourceUrl} target="_blank" rel="noopener noreferrer">
                <em>{f.caption}</em>
              </a>
            ) : (
              <em>{f.caption}</em>
            )}
          </figcaption>
        )}
      </figure>
    )
  }

  if (block.kind === 'mosaic' && block.figures && block.figures.length > 0) {
    const cols = Math.min(3, block.figures.length)
    return (
      <div className={`theo-figure-mosaic theo-figure-mosaic--cols-${cols}`}>
        {block.figures.map((fig, i) => (
          <figure key={i} className="theo-figure-mosaic-item">
            <img
              src={fig.src}
              alt={fig.title || ''}
              loading="lazy"
              onClick={() => onImageClick(lightboxStart + i)}
            />
            {fig.caption && (
              <figcaption>
                {fig.sourceUrl ? (
                  <a href={fig.sourceUrl} target="_blank" rel="noopener noreferrer">
                    <em>{fig.caption}</em>
                  </a>
                ) : (
                  <em>{fig.caption}</em>
                )}
              </figcaption>
            )}
          </figure>
        ))}
      </div>
    )
  }

  return null
}
