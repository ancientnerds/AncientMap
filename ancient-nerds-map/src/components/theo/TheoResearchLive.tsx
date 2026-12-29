/**
 * TheoResearchLive — Full-screen overlay for live research streaming.
 * Connects to SSE stream and renders markdown in real-time with throttled updates.
 * Features NERV-style progress bar, heartbeat LEDs, and pipeline trace with LED indicators.
 */

import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { config } from '../../config'
import type { PipelineEvent, PipelineNodeInstance } from '../../types/pipeline'
import { applyPipelineEvent, PIPELINE_STAGES } from '../../types/pipeline'
import { apiDate, formatDurationMs, formatTokenCount } from '../../utils/formatters'
import { useAuth } from '../../contexts/AuthContext'
import { NervLoadingBar } from '../NervLoadingBar'

// ---------------------------------------------------------------------------
// Theo pipeline progress — weighted stages
// ---------------------------------------------------------------------------

// 'source_audit' removed 2026-08-05: no live SSE event ever carries that
// stage id (see the matching removal in types/pipeline.ts).
// Research-only since 2026-09-26: the run ends at the dossier and the paper
// is written in a Claude session, so 'paper_assembly', 'quality_judge' and
// 'image_generation' are gone with the M3 writing chain.
const THEO_STAGE_WEIGHTS: Record<string, number> = {
  question_analysis: 5,
  web_search: 25,
  specialist_analysis: 35,
  synthesis: 15,
  debate: 15,
  moderator: 5,
}

const THEO_STAGE_ORDER = Object.keys(THEO_STAGE_WEIGHTS)

// ---------------------------------------------------------------------------
// Research phases — the strip across the top of the live view
// ---------------------------------------------------------------------------

export const THEO_PHASES = ['decomposing', 'exploring', 'cross_pollinating', 'synthesizing', 'debating', 'moderating', 'dossier'] as const
type TheoPhase = (typeof THEO_PHASES)[number]

const THEO_PHASE_LABELS: Record<TheoPhase, string> = {
  decomposing: 'DECOMPOSE',
  exploring: 'EXPLORE',
  cross_pollinating: 'CROSS-POLL',
  synthesizing: 'SYNTHESIZE',
  debating: 'DEBATE',
  moderating: 'MODERATE',
  dossier: 'DOSSIER',
}

const PHASE_ORDER: readonly string[] = ['connecting', ...THEO_PHASES, 'done']

/** The research phase a pipeline event moves the live view to, or null when it moves none. */
export function phaseForStage(stage: string, status: string): string | null {
  if (stage === 'decomposition') return status === 'done' ? 'exploring' : 'decomposing'
  if (stage.startsWith('search_') || stage.startsWith('specialist_')) return 'exploring'
  if (stage === 'cross_pollination') return status === 'done' ? 'exploring' : 'cross_pollinating'
  if (stage === 'synthesis') return status === 'done' ? 'debating' : 'synthesizing'
  if (stage === 'debate') return status === 'done' ? 'moderating' : 'debating'
  if (stage === 'moderator') return status === 'done' ? 'dossier' : 'moderating'
  if (stage === 'dossier') return status === 'done' ? 'done' : 'dossier'
  return null
}

/** A terminal 'done' event whose status says the run produced no dossier. */
export function endedWithoutDossier(status: string | null): boolean {
  return status === 'failed' || status === 'cancelled' || status === 'deferred'
}

/** Label of the finished progress bar: COMPLETE only for a run that neither failed nor stopped. */
export function doneLabel(status: string | null, hasError: boolean): string {
  return hasError || endedWithoutDossier(status) ? 'HALTED' : 'COMPLETE'
}

/** Sub-label of the finished progress bar, from the terminal 'done' event's status. */
export function doneSublabel(status: string | null): string {
  if (status === 'researched') return 'DOSSIER READY'
  if (status === 'failed') return 'RESEARCH FAILED'
  if (status === 'cancelled') return 'RESEARCH CANCELLED'
  if (status === 'deferred') return 'RESEARCH DEFERRED'
  return 'RESEARCH FINISHED'
}

// ---------------------------------------------------------------------------
// Search connectors — display names for the backend adapter ids
// (pipeline/lyra/theo_sources.py MultiSourceSearch._init_adapters)
// ---------------------------------------------------------------------------

const CONNECTOR_LABELS: Record<string, string> = {
  ancientnerds_db: 'Ancient Nerds DB',
  ancientnerds_research: 'Own Papers',
  youtube_transcripts: 'YouTube',
  semantic_scholar: 'Semantic Scholar',
  openalex: 'OpenAlex',
  crossref: 'Crossref',
  wikipedia: 'Wikipedia',
  internet_archive: 'Internet Archive',
  minimax: 'Web Search',
  core: 'CORE',
  europeana: 'Europeana',
  smithsonian: 'Smithsonian',
  nara: 'US National Archives',
  direct: 'Direct Link',
}

/** Title-case an adapter id we have no label for yet (new connector shipped). */
function prettifyConnector(name: string): string {
  return name.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
}

function computeTheoProgress(nodes: PipelineNodeInstance[]) {
  let progress = 0
  let activeLabel = ''
  let doneCount = 0
  const totalCount = THEO_STAGE_ORDER.length

  for (const stageId of THEO_STAGE_ORDER) {
    const weight = THEO_STAGE_WEIGHTS[stageId]
    const instances = nodes.filter(n => n.stageId === stageId)

    if (stageId === 'specialist_analysis' && instances.length > 0) {
      // Repeatable — proportional progress
      const doneInstances = instances.filter(n => n.status === 'done' || n.status === 'skip')
      const activeInstances = instances.filter(n => n.status === 'active')
      const total = Math.max(instances.length, 1)
      const completed = doneInstances.length + activeInstances.length * 0.5
      progress += weight * (completed / total)
      if (doneInstances.length === instances.length && instances.length > 0) {
        doneCount++
      } else if (activeInstances.length > 0) {
        const def = PIPELINE_STAGES.find(s => s.id === stageId)
        activeLabel = def?.label?.toUpperCase() || stageId.replace(/_/g, ' ').toUpperCase()
      }
    } else if (instances.length > 0) {
      const node = instances[0]
      if (node.status === 'done' || node.status === 'skip') {
        progress += weight
        doneCount++
      } else if (node.status === 'active') {
        progress += weight * 0.5
        const def = PIPELINE_STAGES.find(s => s.id === stageId)
        activeLabel = def?.label?.toUpperCase() || stageId.replace(/_/g, ' ').toUpperCase()
      }
    }
  }

  return { progress: Math.min(Math.round(progress), 100), activeLabel, doneCount, totalCount }
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

interface TheoResearchLiveProps {
  requestId: string
  question: string
  startedAt?: string
  onClose: () => void
}

export default function TheoResearchLive({ requestId, question, startedAt, onClose }: TheoResearchLiveProps) {
  const [nodes, setNodes] = useState<PipelineNodeInstance[]>([])
  const [displayText, setDisplayText] = useState('')
  const [displayThinking, setDisplayThinking] = useState('')
  const [statusMsg, setStatusMsg] = useState('')
  const [elapsedMs, setElapsedMs] = useState(0)
  const { token } = useAuth()
  const [end, setEnd] = useState<{ status: string | null } | { error: string } | null>(null)
  const done = end !== null
  const streamError = end && 'error' in end ? end.error : null
  const doneStatus = end && 'status' in end ? end.status : null
  const [showThinking, setShowThinking] = useState(true)
  const [showTrace, setShowTrace] = useState(true)
  const [llmCalls, setLlmCalls] = useState(0)
  const [sourcesFound, setSourcesFound] = useState(0)
  const [totalTokens, setTotalTokens] = useState(0)
  const [toolsUsed, setToolsUsed] = useState(0)
  const [specialistInfo, setSpecialistInfo] = useState('')
  const [debateRound, setDebateRound] = useState('')
  const [subtaskProgress, setSubtaskProgress] = useState<{ done: number; total: number }>({ done: 0, total: 1 })

  // V2 angle tracking
  const [angles, setAngles] = useState<Record<string, { topic: string; status: string; claims: number; sources: number; round: number; saturated: boolean; consecutiveZeros: number; rabbitHoles: number; spawnedFrom: string | null }>>({})
  const [researchPhase, setResearchPhase] = useState<string>('connecting')
  const [totalRabbitHoles, setTotalRabbitHoles] = useState(0)
  const [rabbitHoleFlash, setRabbitHoleFlash] = useState<string | null>(null)
  const [selectedPhase, setSelectedPhase] = useState<string | null>(null)

  // Which search connectors the run has sourced from (adapter -> count).
  // Backend sends a run-wide snapshot, so replace rather than merge.
  const [connectors, setConnectors] = useState<Record<string, number>>({})

  // Phase detail data collected from events
  const [phaseDetails, setPhaseDetails] = useState<Record<string, string[]>>({})

  const reportTextRef = useRef('')
  const thinkingRef = useRef('')
  const bodyRef = useRef<HTMLDivElement>(null)

  const startEpoch = startedAt ? apiDate(startedAt).getTime() : NaN
  useEffect(() => {
    if (done || !Number.isFinite(startEpoch)) return
    const iv = setInterval(() => {
      setElapsedMs(Date.now() - startEpoch)
    }, 500)
    return () => clearInterval(iv)
  }, [done, startEpoch])

  // Throttled display sync — max 5 renders/sec
  useEffect(() => {
    if (done) return
    const iv = setInterval(() => {
      setDisplayText(reportTextRef.current)
      setDisplayThinking(thinkingRef.current)
    }, 200)
    return () => clearInterval(iv)
  }, [done])

  // Auto-scroll body (only if near bottom)
  useEffect(() => {
    const el = bodyRef.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100
    if (nearBottom) el.scrollTop = el.scrollHeight
  }, [displayText])

  // Escape key to close
  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  const handleEvent = useCallback((eventType: string, data: Record<string, unknown>) => {
    switch (eventType) {
      case 'pipeline': {
        const pEvent: PipelineEvent = {
          stage: data.stage as string,
          status: data.status as PipelineEvent['status'],
          duration_ms: (data.duration_ms as number) ?? null,
          meta: (data.meta as Record<string, unknown>) ?? null,
        }
        setNodes(prev => applyPipelineEvent(prev, pEvent))

        // Extract enriched metadata from pipeline events
        const meta = data.meta as Record<string, unknown> | undefined
        if (meta) {
          if (typeof meta.llm_calls === 'number') setLlmCalls(meta.llm_calls)
          if (data.stage === 'web_search' && data.status === 'done' && typeof meta.sources_found === 'number') {
            setSourcesFound(meta.sources_found)
          }
        }

        // Subtask LED tracking — reset on stage start, fill on stage done
        if (data.status === 'start') {
          const subtaskTotal = (meta?.subtask_total as number) || 1
          setSubtaskProgress({ done: 0, total: subtaskTotal })
        } else if (data.status === 'done' || data.status === 'skip') {
          setSubtaskProgress(prev => ({ ...prev, done: prev.total }))
        }

        // V2 angle tracking
        const stage = data.stage as string

        // Initialize ALL angles from decomposition done event
        if (stage === 'decomposition' && data.status === 'done' && meta?.angle_topics) {
          const topics = meta.angle_topics as string[]
          setAngles(() => {
            const init: typeof angles = {}
            topics.forEach((topic, i) => {
              init[`pending_${i}`] = { topic, status: 'queued', claims: 0, sources: 0, round: 0, saturated: false, consecutiveZeros: 0, rabbitHoles: 0, spawnedFrom: null }
            })
            return init
          })
        }

        // Update angle status from search/audit/specialist events
        if (meta?.angle && typeof meta.angle === 'string') {
          const angleId = stage.includes('_') ? stage.split('_').slice(1).join('_') : ''
          if (angleId) {
            setAngles(prev => {
              // Find existing by real ID or by topic name (pending entries)
              const matchKey = prev[angleId]
                ? angleId
                : Object.keys(prev).find(k => prev[k].topic === (meta.angle as string))
              if (!matchKey) return prev  // unknown angle, skip
              const base = prev[matchKey]
              const next = { ...prev }
              const updated = { ...base }

              // 'audit_' stages were removed (backend AuditHandler no longer
              // emits pipeline SSE events — its LLM audit body never ran
              // since inception; the handler is now a pure event pass-through,
              // 2026-08-05) — angle status goes straight from 'searched' to
              // 'analyzing', skipping the old 'auditing'/'audited' states.
              if (stage.startsWith('search_') && data.status === 'done') {
                updated.status = 'searched'
                updated.sources = (meta.total_sources as number) || base.sources
                updated.round = (meta.round as number) || base.round
              } else if (stage.startsWith('specialist_') && data.status === 'start') {
                updated.status = 'analyzing'
              } else if (stage.startsWith('specialist_') && data.status === 'done') {
                updated.status = 'analyzed'
                updated.claims = (meta.total_claims as number) || base.claims
                const newClaims = (meta.new_claims as number) || 0
                updated.consecutiveZeros = newClaims === 0 ? base.consecutiveZeros + 1 : 0
                // Rabbit hole tracking
                const rh = (meta.rabbit_holes as number) || 0
                if (rh > 0) {
                  updated.rabbitHoles = base.rabbitHoles + rh
                  setTotalRabbitHoles(prev => prev + rh)
                  // Flash notification
                  const topics = (meta.rabbit_hole_topics as string[]) || []
                  if (topics.length > 0) {
                    setRabbitHoleFlash(topics[0])
                    setTimeout(() => setRabbitHoleFlash(null), 5000)
                  }
                }
              }

              return { ...next, [matchKey]: updated }
            })
          }
        }

        // Track research phase from pipeline stage names
        const nextPhase = phaseForStage(stage, data.status as string)
        if (nextPhase) setResearchPhase(nextPhase)

        // Collect phase details for clickable drilldown
        if (data.status === 'done' && meta) {
          const phaseKey =
            stage === 'decomposition' ? 'decomposing'
            : stage === 'cross_pollination' ? 'cross_pollinating'
            : stage === 'synthesis' ? 'synthesizing'
            : stage === 'debate' ? 'debating'
            : stage === 'moderator' ? 'moderating'
            : stage === 'dossier' ? 'dossier'
            : stage.startsWith('search_') || stage.startsWith('specialist_') ? 'exploring'
            : null
          if (phaseKey) {
            let detail = ''
            if (stage === 'decomposition' && meta.angles) detail = `${meta.angles} angles created`
            else if (stage.startsWith('specialist_') && meta.angle) detail = `${meta.angle}: ${meta.new_claims || 0} new claims (round ${meta.round || '?'})`
            else if (stage === 'cross_pollination' && meta.enriched_angles) detail = `Enriched ${meta.enriched_angles} angles, ${meta.convergent_patterns || 0} convergent patterns`
            else if (stage === 'synthesis' && meta.consensus != null) detail = `${meta.consensus} consensus, ${meta.contested || 0} contested, ${meta.unique || 0} unique`
            else if (stage === 'debate' && meta.rounds) detail = `${meta.rounds} rounds, ${meta.challenges || 0} challenges, ${meta.defenses || 0} defenses`
            else if (stage === 'moderator' && meta.final_claims != null) detail = `${meta.final_claims} final, ${meta.revised_claims || 0} revised, ${meta.speculative_claims || 0} speculative claims`
            else if (stage === 'dossier' && meta.cited_sources != null) detail = `${meta.full_text || 0} of ${meta.cited_sources} cited sources archived in full`
            if (detail) {
              setPhaseDetails(prev => ({ ...prev, [phaseKey]: [...(prev[phaseKey] || []), detail] }))
            }
          }
        }

        // Detect saturation
        if (stage === 'synthesis' && data.status === 'start') {
          setAngles(prev => {
            const next = { ...prev }
            for (const id of Object.keys(next)) {
              next[id] = { ...next[id], saturated: true, status: 'saturated' }
            }
            return next
          })
        }
        break
      }
      case 'token':
        reportTextRef.current += (data.content as string || '')
        break
      case 'thinking':
        thinkingRef.current += (data.content as string || '')
        break
      case 'progress': {
        // Periodic counter snapshot from convergence_orchestrator's
        // deadline-loop — fires every ~30s once the orchestrator returns
        // from decomposition's event cascade. Carries llm_calls,
        // sources_found, tools_used, total_tokens in meta.
        const meta = data.meta as Record<string, unknown> | undefined
        if (meta) {
          if (typeof meta.llm_calls === 'number') setLlmCalls(meta.llm_calls)
          if (typeof meta.sources_found === 'number') setSourcesFound(meta.sources_found)
          if (typeof meta.tools_used === 'number') setToolsUsed(meta.tools_used)
          if (typeof meta.total_tokens === 'number') setTotalTokens(meta.total_tokens)
        }
        break
      }
      case 'status': {
        setStatusMsg(data.content as string || '')
        // Specialist progress
        if (data.specialist_name) {
          setSpecialistInfo(`${data.specialist_name} (${data.specialist_index}/${data.specialist_total})`)
        }
        // Debate round
        if (typeof data.round === 'number') {
          setDebateRound(`ROUND ${data.round}/${data.total_rounds}`)
        }
        // Subtask progress from status events
        if (typeof data.subtask_done === 'number' && typeof data.subtask_total === 'number') {
          setSubtaskProgress({ done: data.subtask_done as number, total: data.subtask_total as number })
        }
        break
      }
      case 'connectors':
        setConnectors((data.counts as Record<string, number>) || {})
        break
      case 'sites':
        break
    }
  }, [])

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    const { signal } = controller
    const MAX_RETRIES = 5
    const BASE_DELAY = 2000
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let processed = 0

    function finish(result: NonNullable<typeof end>) {
      if (signal.aborted) return
      setDisplayText(reportTextRef.current)
      setDisplayThinking(thinkingRef.current)
      setEnd(result)
      controller.abort()
    }

    async function connect(retries: number) {
      if (signal.aborted) return
      try {
        const resp = await fetch(`${config.api.baseUrl}/theo/research/${requestId}/stream`, {
          headers: { Accept: 'text/event-stream', Authorization: `Bearer ${token}` }, signal,
        })
        if (!resp.ok || !resp.body) return finish({ error: `Live updates unavailable (HTTP ${resp.status}).` })

        const reader = resp.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let eventType = ''
        let index = 0
        while (!signal.aborted) {
          const { done: readerDone, value } = await reader.read()
          if (readerDone || signal.aborted) break
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split(/\r?\n/)
          buffer = lines.pop() || ''
          for (const line of lines) {
            if (!line) eventType = ''
            else if (line.startsWith('event: ')) eventType = line.slice(7).trim()
            else if (line.startsWith('data: ')) {
              const data = JSON.parse(line.slice(6))
              const type = eventType || data?.type
              if (!type) return finish({ error: 'Invalid live update.' })
              // A finished request returns only its terminal event. A running
              // one always replays the full event list from index zero.
              if (type === 'done') return finish({ status: typeof data.status === 'string' ? data.status : null })
              if (type === 'error') return finish({ error: 'Research reported an error.' })
              if (type === 'timeout') return finish({ error: 'Live updates timed out. Check your research for the current status.' })
              if (index++ < processed) continue
              handleEvent(type, data)
              processed++
            }
          }
        }
      } catch (error) {
        if (error instanceof SyntaxError) return finish({ error: 'Invalid live update.' })
        // Reconnect on network errors just as on unexpected EOF.
      }
      if (signal.aborted) return
      if (retries >= MAX_RETRIES) return finish({ error: 'Live updates disconnected. Check your research for the current status.' })
      retryTimer = setTimeout(() => connect(retries + 1), BASE_DELAY * 2 ** retries)
    }

    connect(0)
    return () => {
      controller.abort()
      clearTimeout(retryTimer)
    }
  }, [requestId, token, handleEvent])

  const mdComponents = useMemo(() => ({
    a: ({ href, children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => {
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
      return <a {...props} href={href} target="_blank" rel="noopener noreferrer">{children}</a>
    },
  }), [])

  const urlTransform = useCallback((url: string) => {
    const colonIndex = url.indexOf(':')
    if (colonIndex === -1) return url
    const protocol = url.trim().slice(0, colonIndex)
    if (['http', 'https', 'mailto', 'lyra-video', 'lyra-site', 'lyra-coord', 'site', 'youtube'].includes(protocol.toLowerCase())) return url
    return ''
  }, [])

  const doneNodes = nodes.filter(n => n.status === 'done')
  // An error or timeout event, or a terminal 'done' of a run that produced no dossier.
  const halted = !!streamError || (done && endedWithoutDossier(doneStatus))
  const activeNode = nodes.find(n => n.status === 'active')

  // Progress computation
  const { progress, activeLabel, doneCount, totalCount } = useMemo(
    () => computeTheoProgress(nodes), [nodes]
  )

  const handleBackdropClick = useCallback((e: React.MouseEvent) => {
    if (e.target === e.currentTarget) onClose()
  }, [onClose])

  return (
    <div className="theo-overlay" onClick={handleBackdropClick}>
      <div className="theo-overlay-inner" onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="theo-live-header">
          <img src="/images/theo.png" alt="Theo" className="theo-avatar" style={{ width: 80, height: 80, flexShrink: 0 }} />
          <div className="theo-live-header-text">
            <div className="theo-live-question">{question}</div>
            <div className="theo-live-counters" style={{ marginTop: 6 }}>
              <span className="theo-live-counter">
                <span className="theo-heartbeat-leds">
                  {Array.from({ length: 5 }, (_, i) => (
                    <span
                      key={i}
                      className={`theo-hb-led ${
                        halted ? 'theo-hb-led--dead' :
                        done ? 'theo-hb-led--done' :
                        'theo-hb-led--alive'
                      }`}
                      style={{ animationDelay: `${i * 0.3}s` }}
                    />
                  ))}
                </span>
                {Number.isFinite(startEpoch) ? formatDurationMs(elapsedMs) : '—'}
              </span>
              {llmCalls > 0 && (
                <span className="theo-live-counter theo-live-counter--nerv">{llmCalls} LLM calls</span>
              )}
              {toolsUsed > 0 && (
                <span
                  className="theo-live-counter theo-live-counter--nerv"
                  title="Specialists with at least one finding"
                >
                  {toolsUsed} specialists
                </span>
              )}
              {sourcesFound > 0 && (
                <span className="theo-live-counter theo-live-counter--nerv">{sourcesFound} sources</span>
              )}
              {totalTokens > 0 && (
                <span
                  className="theo-live-counter theo-live-counter--nerv"
                  title="Cumulative input + output tokens across every LLM call this run"
                >
                  {formatTokenCount(totalTokens)} tokens
                </span>
              )}
              {totalRabbitHoles > 0 && (
                <span
                  className="theo-live-counter theo-live-counter--nerv"
                  title={`${totalRabbitHoles} new research direction${totalRabbitHoles === 1 ? '' : 's'} spawned during this run`}
                >
                  +{totalRabbitHoles} directions
                </span>
              )}
              {activeNode && !done && (
                <span className="theo-live-stage-readout">
                  {activeNode.meta?.tool as string || activeNode.stageId.replace(/_/g, ' ').toUpperCase()}
                </span>
              )}
            </div>
          </div>
          <button className="theo-live-close" onClick={onClose} aria-label="Close live view">
            ✕
          </button>
        </div>

        {/* Phase Indicator */}
        {!done && (
          <div className="theo-phase-strip">
            {THEO_PHASES.map(phase => {
              const currentIdx = PHASE_ORDER.indexOf(researchPhase)
              const thisIdx = PHASE_ORDER.indexOf(phase)
              const status = thisIdx < currentIdx ? 'done' : thisIdx === currentIdx ? 'active' : 'pending'
              const hasDetails = (phaseDetails[phase] || []).length > 0
              return (
                <button
                  key={phase}
                  className={`theo-phase-box theo-phase-box--${status}${selectedPhase === phase ? ' theo-phase-box--selected' : ''}${hasDetails ? ' theo-phase-box--has-detail' : ''}`}
                  onClick={() => setSelectedPhase(selectedPhase === phase ? null : phase)}
                >
                  {THEO_PHASE_LABELS[phase]}
                </button>
              )
            })}
          </div>
        )}

        {/* Phase detail drilldown */}
        {selectedPhase && (phaseDetails[selectedPhase] || []).length > 0 && (
          <div className="theo-phase-detail">
            {phaseDetails[selectedPhase].map((detail, i) => (
              <div key={i} className="theo-phase-detail-item">{detail}</div>
            ))}
          </div>
        )}

        {/* Rabbit hole flash — surfaced when a specialist finds an
            unexpected research direction worth exploring. */}
        {rabbitHoleFlash && (
          <div className="theo-rabbit-flash">
            <span aria-hidden="true" className="theo-rabbit-flash-icon">&#x25C6;</span>
            <span> New direction: {rabbitHoleFlash}</span>
          </div>
        )}

        {/* NERV Progress Bar */}
        <div className="theo-live-progress">
          {done ? (
            <NervLoadingBar label={doneLabel(doneStatus, !!streamError)} sublabel={streamError ? 'LIVE UPDATES STOPPED' : doneSublabel(doneStatus)} progress={100} counter={`${doneNodes.length || Object.keys(angles).length} stages`} ledsDone={totalCount || Object.keys(angles).length} ledsTotal={totalCount || Object.keys(angles).length} />
          ) : Object.keys(angles).length > 0 ? (() => {
            const angleList = Object.values(angles)
            const saturatedCount = angleList.filter(a => a.saturated).length
            const processedCount = angleList.filter(a => a.claims > 0 || a.saturated).length
            const angleTotal = angleList.length
            // Show phase-level description, not individual angle name.
            // No 'auditing' state anymore — angle.status never reaches it
            // (see the search_/specialist_ handler above).
            const hasAnalyzing = angleList.some(a => a.status === 'analyzing')
            const sublabel = saturatedCount === angleTotal ? 'SYNTHESIZING FINDINGS'
              : hasAnalyzing ? 'SPECIALIST ANALYSIS'
              : processedCount > 0 ? 'EXPLORING ANGLES'
              : 'SEARCHING SOURCES'
            // Use indeterminate until first angle gets processed
            if (processedCount === 0) {
              return <NervLoadingBar label="RESEARCH" sublabel={sublabel} counter={`0 / ${angleTotal} angles`} ledsDone={0} ledsTotal={angleTotal} />
            }
            const angleProgress = Math.round((processedCount / Math.max(angleTotal, 1)) * 100)
            return <NervLoadingBar label="RESEARCH" sublabel={sublabel} progress={angleProgress} counter={`${processedCount} / ${angleTotal} angles`} ledsDone={processedCount} ledsTotal={angleTotal} />
          })() : nodes.length > 0 ? (
            <NervLoadingBar label="RESEARCH" sublabel={specialistInfo.toUpperCase() || debateRound || activeLabel || 'PROCESSING'} progress={progress} counter={`${doneCount} / ${totalCount}`} ledsDone={subtaskProgress.done} ledsTotal={subtaskProgress.total} />
          ) : (
            <NervLoadingBar label="CONNECTING" sublabel="AWAITING PIPELINE" />
          )}
        </div>

        {/* Connectors — which search adapters actually yielded sources */}
        {Object.keys(connectors).length > 0 && (
          <div className="theo-connectors">
            <div className="theo-connectors-label">CONNECTORS</div>
            <div className="theo-connectors-list">
              {Object.entries(connectors)
                .sort((a, b) => b[1] - a[1])
                .map(([name, count]) => (
                  <span
                    key={name}
                    className="theo-connector-chip"
                    title={`${count} source${count === 1 ? '' : 's'} registered via ${name}`}
                  >
                    {CONNECTOR_LABELS[name] || prettifyConnector(name)}
                    <span className="theo-connector-count">{count}</span>
                  </span>
                ))}
            </div>
          </div>
        )}

        {/* V2 Angle Progress Table */}
        {Object.keys(angles).length > 0 && (
          <div className="theo-angles-table">
            {Object.entries(angles).map(([id, angle]) => (
              <div key={id} className={`theo-angle-row theo-angle-row--${angle.saturated ? 'saturated' : angle.status}`}>
                <span className={`theo-angle-led ${angle.saturated ? 'theo-angle-led--done' : angle.status === 'analyzing' ? 'theo-angle-led--active' : angle.claims > 0 ? 'theo-angle-led--has-claims' : ''}`} />
                <span className="theo-angle-topic">{angle.topic}</span>
                <span className="theo-angle-stats">
                  {angle.claims > 0 && <span>{angle.claims} claims</span>}
                </span>
                {angle.rabbitHoles > 0 && (
                  <span
                    className="theo-angle-rabbit"
                    title={`${angle.rabbitHoles} new direction${angle.rabbitHoles === 1 ? '' : 's'} spawned from this angle`}
                  >
                    +{angle.rabbitHoles}
                  </span>
                )}
                <span className="theo-angle-convergence">
                  {angle.saturated && <span className="theo-angle-check">&#10003;</span>}
                </span>
              </div>
            ))}
          </div>
        )}

        {!done && (
          <div style={{ textAlign: 'center', padding: '4px 12px', fontSize: 11, color: 'var(--text-dimmed)', borderBottom: '1px solid var(--border-default)' }}>
            You can close this window — research continues in the background. Come back anytime.
          </div>
        )}

        {/* Body — scrollable markdown area */}
        <div className="theo-live-body theo-md-body" ref={bodyRef}>
          {streamError && <div className="theo-live-status" role="alert">{streamError}</div>}
          {displayText ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents} urlTransform={urlTransform}>
              {displayText}
            </ReactMarkdown>
          ) : done ? (
            !streamError && <div className="theo-live-status">{doneSublabel(doneStatus)}</div>
          ) : statusMsg ? (
            <div className="theo-live-status">{statusMsg}</div>
          ) : activeNode ? (
            <div className="theo-live-status">
              {activeNode.meta?.tool as string || activeNode.stageId.replace(/_/g, ' ')}...
            </div>
          ) : (
            <div className="theo-live-status">Connecting to research stream...</div>
          )}
        </div>

        {/* Footer — collapsible thinking + pipeline trace */}
        <div className="theo-live-footer">
          {/* Thinking section */}
          {displayThinking && (
            <div className="theo-live-thinking" style={{ border: 'none', borderRadius: 0 }}>
              <div
                className="theo-live-thinking-label"
                onClick={() => setShowThinking(!showThinking)}
              >
                {showThinking ? '▾' : '▸'} Thinking
              </div>
              {showThinking && (
                <div className="theo-live-thinking-text">{displayThinking}</div>
              )}
            </div>
          )}

          {/* Pipeline trace — LED indicators */}
          {nodes.length > 0 && (
            <>
              <button
                className="theo-trace-toggle"
                onClick={() => setShowTrace(!showTrace)}
              >
                {showTrace ? '▾' : '▸'} Pipeline trace ({doneNodes.length} stages)
              </button>
              {showTrace && (
                <div className="theo-trace-body">
                  {nodes.map(node => (
                    <div key={node.instanceId} className="theo-trace-entry">
                      <span className="theo-trace-stage">
                        <span className={`theo-trace-led theo-trace-led--${node.status}`} />
                        {node.meta?.tool as string || node.stageId.replace(/_/g, ' ')}
                      </span>
                      <span className="theo-trace-dur">
                        {node.duration_ms != null ? formatDurationMs(node.duration_ms) : node.status === 'active' ? '...' : ''}
                      </span>
                      {node.status === 'error' && node.meta?.error ? (
                        <div className="theo-trace-error">{String(node.meta.error)}</div>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
