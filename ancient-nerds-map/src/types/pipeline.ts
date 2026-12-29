/**
 * Pipeline visualization types — single source of truth for Lyra pipeline tracing.
 */

export type PipelineNodeStatus = 'idle' | 'active' | 'done' | 'error' | 'skip'

export interface PipelineEvent {
  stage: string
  status: 'start' | 'done' | 'error' | 'skip'
  duration_ms: number | null
  meta: Record<string, unknown> | null
}

export interface PipelineNodeInstance {
  instanceId: string
  stageId: string
  status: PipelineNodeStatus
  duration_ms: number | null
  meta: Record<string, unknown> | null
  startedAt: number | null
}

export interface PipelineTrace {
  nodes: PipelineNodeInstance[]
  isLive: boolean
}

export interface PipelineNodeDef {
  id: string
  label: string
  sublabel?: string
  parallelGroup?: string
  isRepeatable?: boolean
  parentId?: string
}

export const PIPELINE_STAGES: PipelineNodeDef[] = [
  { id: 'pipeline_init', label: 'Pipeline Init', sublabel: 'Model & config' },
  { id: 'auto_retrieve', label: 'Auto-Retrieve', sublabel: 'Qdrant hybrid search', parallelGroup: 'phase1' },
  { id: 'filter_extraction', label: 'Filter Extraction', sublabel: 'LLM-structured filters', parallelGroup: 'phase1' },
  { id: 'news_augmentation', label: 'News Augmentation', sublabel: 'SQL + deduplication' },
  { id: 'context_assembly', label: 'Context Assembly', sublabel: 'System prompt + history' },
  { id: 'pre_stream_emit', label: 'Pre-emit Sites/News', sublabel: 'Map highlights' },
  { id: 'llm_round', label: 'LLM Round', sublabel: 'Streaming + reasoning', isRepeatable: true },
  { id: 'tool_call', label: 'Tool Call', parentId: 'llm_round', isRepeatable: true },
  { id: 'done_credits', label: 'Done', sublabel: 'Credits + achievements' },
  // Theo research pipeline stages
  { id: 'question_analysis', label: 'Question Analysis', sublabel: 'Decomposition + specialist selection' },
  { id: 'web_search', label: 'Web Research', sublabel: 'MiniMax search API' },
  // 'source_audit' removed 2026-08-05: no live pipeline path ever emits a
  // flat "source_audit" SSE stage — the V2 convergence pipeline uses
  // per-angle "audit_<id>" naming, and that stage's own LLM audit body
  // never ran since inception (see AuditHandler, angle_audit.py). This
  // node was permanently inert.
  { id: 'specialist_analysis', label: 'Specialist Analysis', sublabel: 'Per-specialist M2.7 analysis', isRepeatable: true },
  { id: 'synthesis', label: 'Cross-Source Synthesis', sublabel: 'Argument mapping' },
  { id: 'debate', label: 'Specialist Debate', sublabel: 'Challenge & defense rounds' },
  { id: 'moderator', label: 'Moderator Review', sublabel: 'Final positions + devil\'s advocate' },
  { id: 'dossier', label: 'Dossier', sublabel: 'Archive completion + manifest' },
  { id: 'paper_assembly', label: 'Paper Assembly', sublabel: 'Academic formatting + citation audit' },
  { id: 'quality_judge', label: 'Quality Judge', sublabel: 'Verification + backward routing' },
  { id: 'image_generation', label: 'Illustrations', sublabel: 'Picking banner hero from inline images' },
  // V2 Convergence Pipeline stages
  { id: 'decomposition', label: 'Decomposition', sublabel: 'Angle planning' },
  { id: 'cross_pollination', label: 'Cross-Pollination', sublabel: 'Interdisciplinary sharing' },
  { id: 'presentation', label: 'Presentation', sublabel: 'Format check' },
  { id: 'fact_check', label: 'Fact Check', sublabel: 'Citation verification' },
]

/** Elapsed time of a trace. Stages of one parallelGroup ran at the same time and count
 *  once. A tool call runs inside its round. Null while no stage has taken any time. */
export function pipelineTotalMs(nodes: PipelineNodeInstance[]): number | null {
  const spans = new Map<string, number>()
  for (const node of nodes) {
    const stage = PIPELINE_STAGES.find(s => s.id === node.stageId)
    if (!node.duration_ms || stage?.parentId) continue
    const span = stage?.parallelGroup ?? node.instanceId
    spans.set(span, Math.max(spans.get(span) ?? 0, node.duration_ms))
  }
  return spans.size ? [...spans.values()].reduce((sum, ms) => sum + ms, 0) : null
}

export function formatMs(ms: number | null): string {
  if (ms === null) return ''
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

export interface ToolDef {
  name: string
  label: string
  backend: string
}

export const TOOL_REGISTRY: ToolDef[] = [
  // PostgreSQL tools
  { name: 'search_sites',     label: 'search_sites',     backend: 'PostgreSQL' },
  { name: 'get_site_details', label: 'get_site_details', backend: 'PostgreSQL' },
  { name: 'search_news',      label: 'search_news',      backend: 'PostgreSQL' },
  { name: 'search_radar',     label: 'search_radar',     backend: 'PostgreSQL' },
  { name: 'list_channels',    label: 'list_channels',    backend: 'PostgreSQL' },
  { name: 'get_site_images',  label: 'get_site_images',  backend: 'PostgreSQL' },
  // Qdrant tools
  { name: 'vector_search',       label: 'vector_search',       backend: 'Qdrant' },
  { name: 'search_articles',     label: 'search_articles',     backend: 'Qdrant' },
  { name: 'search_empires',      label: 'search_empires',      backend: 'Qdrant' },
  // Seshat tools
  { name: 'get_empire_data', label: 'get_empire_data', backend: 'Seshat' },
  // Anthropic server-side tools
  { name: 'web_search', label: 'web_search', backend: 'Anthropic' },
]

/** What the chat can search, for the texts that say so on a page that loads no such count.
 *  publicNumbers.test.tsx compares the values with their sources. */
export const CHAT_REACH = {
  /** search_sites reads every shown site: 1,759,716 on 2026-12-29, rounded down. */
  sites: '1.7M+',
  /** Polities in data/seshat/polities.json, behind get_empire_data and search_empires.
   *  The borders on the globe are a different list, data/empires.generated.json. */
  empires: 46,
  /** pipeline/lyra/channels.json, which the pipeline copies to the database. */
  channels: 40,
}

/**
 * Pure function: apply a backend pipeline event to the node list.
 * Repeatable stages (llm_round, tool_call) create new instances on each "start".
 * Non-repeatable stages transition idle → active → done/error/skip.
 */
export function applyPipelineEvent(
  nodes: PipelineNodeInstance[],
  event: PipelineEvent,
): PipelineNodeInstance[] {
  const stageDef = PIPELINE_STAGES.find(s => s.id === event.stage)
  if (!stageDef) return nodes

  if (event.status === 'start') {
    if (stageDef.isRepeatable) {
      // Count existing instances of this stage to generate unique ID
      const count = nodes.filter(n => n.stageId === event.stage).length
      const instanceId = `${event.stage}_${count}`
      return [
        ...nodes,
        {
          instanceId,
          stageId: event.stage,
          status: 'active',
          duration_ms: null,
          meta: event.meta,
          startedAt: performance.now(),
        },
      ]
    }
    // Non-repeatable: find existing or create
    const existing = nodes.find(n => n.stageId === event.stage)
    if (existing) {
      return nodes.map(n =>
        n === existing
          ? { ...n, status: 'active' as const, startedAt: performance.now(), meta: event.meta }
          : n,
      )
    }
    return [
      ...nodes,
      {
        instanceId: event.stage,
        stageId: event.stage,
        status: 'active',
        duration_ms: null,
        meta: event.meta,
        startedAt: performance.now(),
      },
    ]
  }

  // done / error / skip
  const status: PipelineNodeStatus =
    event.status === 'done' ? 'done' : event.status === 'error' ? 'error' : 'skip'

  if (stageDef.isRepeatable) {
    // Find the last active instance of this stage
    let idx = -1
    for (let i = nodes.length - 1; i >= 0; i--) {
      if (nodes[i].stageId === event.stage && nodes[i].status === 'active') { idx = i; break }
    }
    if (idx >= 0) {
      const updated = [...nodes]
      updated[idx] = {
        ...updated[idx],
        status,
        duration_ms: event.duration_ms,
        meta: event.meta
          ? updated[idx].meta ? { ...updated[idx].meta, ...event.meta } : event.meta
          : updated[idx].meta,
      }
      return updated
    }
    // No active instance — create a completed one
    const count = nodes.filter(n => n.stageId === event.stage).length
    return [
      ...nodes,
      {
        instanceId: `${event.stage}_${count}`,
        stageId: event.stage,
        status,
        duration_ms: event.duration_ms,
        meta: event.meta,
        startedAt: null,
      },
    ]
  }

  // Non-repeatable: update or create
  const existing = nodes.find(n => n.stageId === event.stage)
  if (existing) {
    return nodes.map(n =>
      n === existing
        ? { ...n, status, duration_ms: event.duration_ms, meta: event.meta ?? n.meta }
        : n,
    )
  }
  return [
    ...nodes,
    {
      instanceId: event.stage,
      stageId: event.stage,
      status,
      duration_ms: event.duration_ms,
      meta: event.meta,
      startedAt: null,
    },
  ]
}
