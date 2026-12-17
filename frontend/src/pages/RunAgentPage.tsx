import React, { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Play, Loader2, Check, ExternalLink, ArrowRight, Info, AlertCircle } from 'lucide-react';
import { api } from '../services/api';
import { REPLAY } from '../services/replay';
import { useWorkspace } from '../state/workspace';
import { useSession } from '../state/session';
import { useToast } from '../lib/toast';
import { paths } from '../lib/paths';
import { RunCells } from '../components/ui';
import { PageSkeleton } from '../components/Skeleton';

const CATEGORIES = ['positive', 'negative', 'boundary', 'security', 'regression'];

export const STAGES = [
  { label: 'Read the endpoint contract', tags: ['launch', 'config', 'discovery'] },
  { label: 'Retrieve rules and past bugs', tags: ['rag'] },
  { label: 'Write test cases', tags: ['generation'] },
  { label: 'Check tests against the contract', tags: ['validation', 'self-repair', 'repair'] },
  { label: 'Send requests to the API', tags: ['execution'] },
  { label: 'Classify every failure', tags: ['evaluation', 'persistence'] },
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

const LINE_DELAY_MS = 110;
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

type Phase = 'idle' | 'running' | 'playing' | 'done' | 'failed';

export default function RunAgentPage() {
  const { project, endpoints, loading, refresh } = useWorkspace();
  const { meta } = useSession();
  const notify = useToast();
  const [params, setParams] = useSearchParams();
  const defaultTarget = meta?.demo_mode ? meta.demo_target_base_url : null;

  const [targetBaseUrl, setTargetBaseUrl] = useState(defaultTarget || 'http://localhost:8000');
  useEffect(() => {
    if (defaultTarget) setTargetBaseUrl(defaultTarget);
  }, [defaultTarget]);
  const [objective, setObjective] = useState('Test boundaries, reject invalid payloads, and look for defects the contract does not allow.');
  const [categories, setCategories] = useState<string[]>(CATEGORIES);
  const [authToken, setAuthToken] = useState('');

  const [phase, setPhase] = useState<Phase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [stage, setStage] = useState(-1);
  const [result, setResult] = useState<any | null>(null);
  const logBox = useRef<HTMLDivElement>(null);
  const timers = useRef<number[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  useEffect(() => {
    if (logBox.current) logBox.current.scrollTop = logBox.current.scrollHeight;
  }, [lines]);

  if (!project || loading) return <PageSkeleton />;

  const endpointId = params.get('endpoint') || '';
  const endpoint = endpoints.find((e) => e.id === endpointId) || null;
  const busy = phase === 'running' || phase === 'playing';
  // The static replay can only play back the recorded run, so its settings are fixed.
  const locked = busy || REPLAY;

  const toggleCategory = (cat: string) => {
    if (locked) return;
    if (categories.includes(cat)) {
      if (categories.length > 1) setCategories(categories.filter((c) => c !== cat));
    } else setCategories([...categories, cat]);
  };

  /** Replay the agent's real log line by line, ticking off each stage as its lines arrive. */
  const playBack = (log: string[], onDone: () => void) => {
    if (reducedMotion()) {
      setLines(log);
      setStage(STAGES.length);
      onDone();
      return;
    }
    setPhase('playing');
    log.forEach((line, i) => {
      timers.current.push(
        window.setTimeout(() => {
          setLines((prev) => [...prev, line]);
          const s = stageOf(line);
          if (s >= 0) setStage((cur) => Math.max(cur, s));
          if (i === log.length - 1) {
            setStage(STAGES.length);
            onDone();
          }
        }, i * LINE_DELAY_MS)
      );
    });
  };

  const launch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!endpoint) return;
    timers.current.forEach(clearTimeout);
    timers.current = [];
    setPhase('running');
    setError(null);
    setResult(null);
    setLines([]);
    setStage(0);
    try {
      const res = await api.launchWorkflow(project.id, {
        endpoint_id: endpoint.id,
        target_base_url: targetBaseUrl,
        testing_objective: objective,
        categories,
        auth_token_override: authToken.trim() || undefined,
        max_repair_attempts: 2,
      });
      const log: string[] = res.execution_logs?.length ? res.execution_logs : [`[EXECUTION] ${res.total_tests_executed} tests run`];
      playBack(log, () => {
        setResult(res);
        setPhase('done');
        refresh();
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'The run failed';
      setError(message);
      setPhase('failed');
      setLines((prev) => [...prev, `[ERROR] Run stopped: ${message}`]);
      notify(message, 'error');
    }
  };

  const metrics = result?.metrics || {};
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 tabIndex={-1}>Run the agent</h1>
          <p className="lead">
            Pick an endpoint. The agent reads its contract, retrieves related rules and bug reports, writes tests, checks them against
            the contract, sends them to your API and labels each failure.
          </p>
        </div>
      </header>

      <div className="grid-launch">
        <section className="card" aria-label="Run settings">
          <form onSubmit={launch} style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div className="field">
              <label htmlFor="select-target-endpoint" className="field-label">
                Endpoint
              </label>
              <select
                id="select-target-endpoint"
                className="select"
                value={endpoint?.id || ''}
                onChange={(e) => {
                  const next = new URLSearchParams(params);
                  if (e.target.value) next.set('endpoint', e.target.value);
                  else next.delete('endpoint');
                  setParams(next, { replace: true });
                }}
                required
                disabled={busy}
              >
                <option value="">Choose an endpoint</option>
                {endpoints.map((ep) => (
                  <option key={ep.id} value={ep.id}>
                    {ep.method} {ep.path}
                    {ep.summary ? ` · ${ep.summary}` : ''}
                  </option>
                ))}
              </select>
            </div>

            {REPLAY && (
              <div id="replay-launch-note" className="notice">
                <Info size={16} strokeWidth={1.5} />
                <span>
                  This replays a real recorded run against the bundled sample API, so the settings below are fixed. Open the live demo
                  to change them.
                </span>
              </div>
            )}

            <div className="field">
              <label htmlFor="input-target-base-url" className="field-label">
                Target base URL
              </label>
              <input
                id="input-target-base-url"
                type="url"
                className="input mono"
                style={{ fontSize: '13px' }}
                placeholder="https://api.example.com"
                value={targetBaseUrl}
                onChange={(e) => setTargetBaseUrl(e.target.value)}
                required
                disabled={locked}
              />
            </div>

            <div className="field">
              <label htmlFor="textarea-testing-objective" className="field-label">
                Instructions for the agent
              </label>
              <textarea
                id="textarea-testing-objective"
                className="textarea"
                rows={3}
                placeholder="What to focus on"
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
                disabled={locked}
              />
            </div>

            <fieldset className="field" style={{ border: 'none' }}>
              <legend className="field-label" style={{ marginBottom: '8px' }}>
                Test types
              </legend>
              <div className="chips">
                {CATEGORIES.map((cat) => {
                  const on = categories.includes(cat);
                  return (
                    <button
                      type="button"
                      key={cat}
                      id={`btn-cat-${cat}`}
                      aria-pressed={on}
                      onClick={() => toggleCategory(cat)}
                      disabled={locked}
                      className={`chip${on ? ' on' : ''}`}
                      style={{ textTransform: 'capitalize' }}
                    >
                      {on && <Check size={14} strokeWidth={2} />}
                      {cat}
                    </button>
                  );
                })}
              </div>
            </fieldset>

            <div className="field">
              <label htmlFor="input-auth-token" className="field-label">
                Bearer token <span className="muted" style={{ fontWeight: 400 }}>optional</span>
              </label>
              <input
                id="input-auth-token"
                type="password"
                className="input mono"
                style={{ fontSize: '13px' }}
                autoComplete="off"
                placeholder={defaultTarget && targetBaseUrl === defaultTarget ? 'Not needed for the demo API' : 'For protected endpoints'}
                value={authToken}
                onChange={(e) => setAuthToken(e.target.value)}
                disabled={locked}
              />
            </div>

            <button id="btn-trigger-workflow" type="submit" className="btn btn-primary btn-lg btn-block" disabled={busy || !endpoint}>
              {busy ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Play size={16} strokeWidth={1.5} />}
              {busy ? 'Running' : 'Run agent'}
            </button>
          </form>
        </section>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
          <section className="card" aria-label="Pipeline">
            <ol className="steps" aria-live="polite">
              {STAGES.map((s, i) => {
                const state = stage > i || phase === 'done' ? 'done' : stage === i && busy ? 'active' : 'idle';
                return (
                  <li key={s.label} className={`step ${state}`} aria-current={state === 'active' ? 'step' : undefined}>
                    <span className="step-mark">
                      {state === 'done' ? (
                        <Check size={12} strokeWidth={2} />
                      ) : state === 'active' ? (
                        <Loader2 size={12} strokeWidth={1.5} className="spin" />
                      ) : (
                        i + 1
                      )}
                    </span>
                    {s.label}
                  </li>
                );
              })}
            </ol>
          </section>

          <section className="terminal" aria-label="Agent log">
            <div className="terminal-head">
              <span>Agent log</span>
              <span className="mono muted" style={{ fontSize: '12px' }}>
                {lines.length} lines
              </span>
            </div>
            <div id="terminal-log-output" className="terminal-body" ref={logBox}>
              {lines.length === 0 ? (
                <div className="muted">{phase === 'running' ? 'Waiting for the agent' : 'The log appears here while the agent runs'}</div>
              ) : (
                lines.map((line, idx) => {
                  const { tag, msg } = splitLog(line);
                  const kind = tag === 'error' ? 'error' : tag === 'launch' || tag === 'stage' ? 'stage' : '';
                  return (
                    <div key={idx} className={`log-line ${kind}`}>
                      <span className="log-tag">{tag}</span>
                      <span className="log-msg">{msg}</span>
                    </div>
                  );
                })
              )}
            </div>
          </section>

          {error && (
            <div className="notice notice-error" role="alert">
              <AlertCircle size={16} strokeWidth={1.5} />
              <span>{error}</span>
            </div>
          )}

          {result && phase === 'done' && (
            <section className="card result-card" aria-live="polite">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                  <span style={{ fontWeight: 500 }}>Run finished</span>
                  <span className="mono muted" style={{ fontSize: '12px' }}>
                    {result.run_uuid}
                  </span>
                </div>
                <div className="secondary" style={{ fontSize: '13px', margin: '4px 0 12px' }}>
                  <span className="num">{result.total_tests_generated}</span> written · <span className="num">{result.total_tests_executed}</span>{' '}
                  run · <span className="num">{metrics.pass_rate}%</span> passed
                </div>
                {metrics.total_tests !== undefined && (
                  <RunCells
                    run={{
                      total_tests: metrics.total_tests,
                      passed_tests: metrics.passed_tests ?? 0,
                      failed_tests: metrics.failed_tests ?? 0,
                      error_tests: metrics.error_tests ?? 0,
                    }}
                  />
                )}
              </div>
              <div className="actions">
                <button
                  type="button"
                  onClick={() => api.openReport(project.id, result.run_uuid, 'view').catch((e: Error) => notify(e.message, 'error'))}
                  className="btn btn-secondary"
                >
                  <ExternalLink size={16} strokeWidth={1.5} />
                  Open report
                </button>
                <Link to={paths.run(project.slug, result.run_uuid)} className="btn btn-primary">
                  See results
                  <ArrowRight size={16} strokeWidth={1.5} />
                </Link>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
