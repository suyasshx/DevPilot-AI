import { useEffect, useReducer, useRef } from 'react';
import { api } from '../services/api';
import { StreamEvent } from './sse';

export const STAGES = [
  { label: 'Read the endpoint contract', tags: ['discovery'] },
  { label: 'Retrieve rules and past bugs', tags: ['rag'] },
  { label: 'Write test cases', tags: ['generation'] },
  { label: 'Check tests against the contract', tags: ['validation', 'self-repair'] },
  { label: 'Add tests for unchecked rules', tags: ['coverage'] },
  { label: 'Send requests to the API', tags: ['execution', 'setup', 'rerun'] },
  { label: 'Classify every failure', tags: ['evaluation'] },
];

/** Splits "[STAGE] message" log lines into tag and message. */
export function splitLog(line: string): { tag: string; msg: string } {
  const m = line.match(/^\[([A-Z_-]+)\]\s?(.*)$/);
  return m ? { tag: m[1].toLowerCase(), msg: m[2] } : { tag: '', msg: line };
}

/** Index of the pipeline stage a log line belongs to (-1 when it names none). */
export function stageOf(line: string): number {
  const { tag } = splitLog(line);
  return STAGES.findIndex((s) => s.tags.includes(tag));
}

export const FINISHED = ['completed', 'failed', 'cancelled'];
export const isFinished = (status: string) => FINISHED.includes(status);

export interface LiveResult {
  test_id_code: string;
  status: 'passed' | 'failed' | 'error';
}

export interface LiveRun {
  status: 'waiting' | 'running' | 'completed' | 'failed' | 'cancelled';
  lines: string[];
  results: LiveResult[];
  stage: number;
  endpoint: { index: number; count: number; method: string; path: string } | null;
}

export const EMPTY: LiveRun = { status: 'waiting', lines: [], results: [], stage: -1, endpoint: null };
const MAX_LINES = 1500;

/** The state of a run after one more event from its stream. */
export function applyEvent(run: LiveRun, event: StreamEvent | null): LiveRun {
  if (!event) return EMPTY;
  const { type, data } = event;
  if (type === 'log') {
    const stage = stageOf(data.message);
    return {
      ...run,
      status: 'running',
      lines: [...run.lines, data.message].slice(-MAX_LINES),
      // Setting up a resource happens in the middle of a stage, so the list never moves backwards...
      stage: Math.max(run.stage, stage),
    };
  }
  // ...except when the next endpoint starts.
  if (type === 'endpoint') return { ...run, status: 'running', endpoint: data, stage: 0 };
  if (type === 'result') return { ...run, status: 'running', results: [...run.results, data] };
  if (isFinished(type)) return { ...run, status: type as LiveRun['status'], stage: type === 'completed' ? STAGES.length : run.stage };
  return run;
}

/** Follows a run live until it ends. Pass null to follow nothing. */
export function useRunStream(projectId: string | undefined, runId: string | null, onFinished?: (status: string) => void): LiveRun {
  const [run, dispatch] = useReducer(applyEvent, EMPTY);
  const finished = useRef(onFinished);
  useEffect(() => {
    finished.current = onFinished;
  });
  useEffect(() => {
    if (!projectId || !runId) return;
    const stop = new AbortController();
    dispatch(null);
    api
      .followRun(projectId, runId, dispatch, stop.signal)
      .then((status) => {
        if (!stop.signal.aborted) finished.current?.(status);
      })
      .catch(() => undefined);
    return () => stop.abort();
  }, [projectId, runId]);
  return run;
}
