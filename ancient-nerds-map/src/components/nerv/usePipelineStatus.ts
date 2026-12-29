import { useState, useEffect } from 'react';

export interface StepData {
  count: number;
  elapsed: number;
  status: 'done' | 'fail' | 'skip' | 'run';
  error?: string;
}

export interface PipelineStatus {
  pipeline: string;
  status: 'online' | 'offline';
  last_heartbeat: string | null;
  last_cycle_ok: boolean;
  /** Why the last run failed, or why it stopped. Null when it did not. */
  last_error: string | null;
  total_elapsed: number | null;
  steps: Record<string, StepData>;
}

export function pipelineStatusLabel(data: PipelineStatus | null, error: string | null) {
  if (error) return 'UNKNOWN';
  return data?.status === 'online' ? 'LIVE' : data?.status === 'offline' ? 'OFFLINE' : 'UNKNOWN';
}

type PollResult =
  | { pipeline: string; data: PipelineStatus; error: null }
  | { pipeline: string; data: null; error: string };

export function usePipelineStatus(pipeline: 'news' | 'radar' | 'article', pollInterval = 60000) {
  const [result, setResult] = useState<PollResult | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let pending = false;
    const fetchStatus = async () => {
      if (pending) return;
      pending = true;
      try {
        const res = await fetch(`/api/news/pipeline-status?pipeline=${pipeline}`, { signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data: PipelineStatus = await res.json();
        if (!signal.aborted) setResult({ pipeline, data, error: null });
      } catch (err) {
        if (!signal.aborted) setResult({ pipeline, data: null, error: err instanceof Error ? err.message : 'Fetch failed' });
      } finally {
        pending = false;
      }
    };
    fetchStatus();
    const id = setInterval(fetchStatus, pollInterval);
    return () => { clearInterval(id); controller.abort(); };
  }, [pipeline, pollInterval]);

  return result?.pipeline === pipeline
    ? { data: result.data, error: result.error, loading: false }
    : { data: null, error: null, loading: true };
}
