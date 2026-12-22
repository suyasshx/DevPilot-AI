import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Play, Loader2, Check, ExternalLink, ArrowRight, Info, AlertCircle, Square } from 'lucide-react';
import { api } from '../services/api';
import { REPLAY } from '../services/replay';
import { useWorkspace } from '../state/workspace';
import { useSession } from '../state/session';
import { useToast } from '../lib/toast';
import { paths } from '../lib/paths';
import { STAGES, useRunStream } from '../lib/useRunStream';
import { RunLog } from '../components/RunLog';
import { LiveCells } from '../components/LiveCells';
import { TestRun } from '../types/api';
import { PageSkeleton } from '../components/Skeleton';

const CATEGORIES = ['positive', 'negative', 'boundary', 'security', 'regression'];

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
  const [readOnly, setReadOnly] = useState(false);

  const [starting, setStarting] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TestRun | null>(null);
  const live = useRunStream(project?.id, runId, async (status) => {
    if (!project || !runId) return;
    refresh();
    if (status === 'completed') setResult(await api.getRunDetail(project.id, runId).catch(() => null));
    else if (status === 'failed') setError('The run stopped before it finished. The last line of the log says why.');
  });

  if (!project || loading) return <PageSkeleton />;

  const wholeApi = params.get('scope') === 'all';
  const endpointId = params.get('endpoint') || '';
  const endpoint = endpoints.find((e) => e.id === endpointId) || null;
  const busy = starting || (runId !== null && (live.status === 'waiting' || live.status === 'running'));
  // The static replay can only play back the recorded run, so its settings are fixed.
  const locked = busy || REPLAY;
  const ready = wholeApi ? endpoints.length > 0 : endpoint !== null;

  const setScope = (all: boolean) => {
    const next = new URLSearchParams(params);
    if (all) next.set('scope', 'all');
    else next.delete('scope');
    setParams(next, { replace: true });
  };

  const toggleCategory = (cat: string) => {
    if (locked) return;
    if (categories.includes(cat)) {
      if (categories.length > 1) setCategories(categories.filter((c) => c !== cat));
    } else setCategories([...categories, cat]);
  };

  const launch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready || busy) return;
    setStarting(true);
    setError(null);
    setResult(null);
    setRunId(null);
    try {
      const started = await api.startRun(project.id, {
        endpoint_ids: wholeApi || !endpoint ? undefined : [endpoint.id],
        target_base_url: targetBaseUrl,
        testing_objective: objective,
        categories,
        auth_token_override: authToken.trim() || undefined,
        read_only: readOnly,
      });
      setRunId(started.id);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'The run could not be started';
      setError(message);
      notify(message, 'error');
    } finally {
      setStarting(false);
    }
  };

  const stop = () =>
    runId && api.cancelRun(project.id, runId).catch((e: Error) => notify(e.message, 'error'));

  const metrics = result?.summary_metrics;
  const coverage = metrics?.coverage;
  const failing = result ? result.failed_tests + result.error_tests : 0;
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 tabIndex={-1}>Run the agent</h1>
          <p className="lead">
            The agent reads the contract, retrieves related rules and bug reports, writes tests, adds one for every rule nothing checks
            yet, sends them to your API and labels each failure.
          </p>
        </div>
      </header>

      <div className="grid-launch">
        <section className="card" aria-label="Run settings">
          <form onSubmit={launch} style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <fieldset className="field" style={{ border: 'none' }}>
              <legend className="field-label" style={{ marginBottom: '8px' }}>
                What to test
              </legend>
              <div className="seg" style={{ alignSelf: 'flex-start' }}>
                <button type="button" id="btn-scope-one" aria-pressed={!wholeApi} className={wholeApi ? '' : 'active'} onClick={() => setScope(false)} disabled={busy}>
                  One endpoint
                </button>
                <button type="button" id="btn-scope-all" aria-pressed={wholeApi} className={wholeApi ? 'active' : ''} onClick={() => setScope(true)} disabled={busy}>
                  Whole API
                  <span className="count">{endpoints.length}</span>
                </button>
              </div>
            </fieldset>

            {!wholeApi && (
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
            )}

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
                Credential <span className="muted" style={{ fontWeight: 400 }}>optional</span>
              </label>
              <input
                id="input-auth-token"
                type="password"
                className="input mono"
                style={{ fontSize: '13px' }}
                autoComplete="off"
                placeholder={defaultTarget && targetBaseUrl === defaultTarget ? 'Not needed for the demo API' : 'Bearer token, API key or user:password'}
                value={authToken}
                onChange={(e) => setAuthToken(e.target.value)}
                disabled={locked}
              />
            </div>

            <label className="check">
              <input id="input-read-only" type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} disabled={locked} />
              <span>
                Read only
                <span className="field-hint">Send only requests that can't change data (GET, HEAD, OPTIONS)</span>
              </span>
            </label>

            {busy ? (
              <button key="stop" id="btn-stop-run" type="button" className="btn btn-secondary btn-lg btn-block" onClick={stop} disabled={!runId || REPLAY}>
                {REPLAY || !runId ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Square size={14} strokeWidth={1.5} />}
                {REPLAY || !runId ? 'Running' : 'Stop the run'}
              </button>
            ) : (
              <button key="run" id="btn-trigger-workflow" type="submit" className="btn btn-primary btn-lg btn-block" disabled={!ready}>
                <Play size={16} strokeWidth={1.5} />
                Run agent
              </button>
            )}
          </form>
        </section>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
          <section className="card" aria-label="Pipeline">
            {live.endpoint && live.endpoint.count > 1 && (
              <p className="live-endpoint" id="live-endpoint">
                <span className="muted num">
                  Endpoint {live.endpoint.index} of {live.endpoint.count}
                </span>{' '}
                <span className="mono">
                  {live.endpoint.method} {live.endpoint.path}
                </span>
              </p>
            )}
            <ol className="steps">
              {STAGES.map((s, i) => {
                const state = live.stage > i || live.status === 'completed' ? 'done' : live.stage === i && busy ? 'active' : 'idle';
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
            <LiveCells results={live.results} />
          </section>

          <RunLog lines={live.lines} empty={busy ? 'Waiting for the agent' : 'The log appears here while the agent runs'} />

          {error && (
            <div className="notice notice-error" role="alert">
              <AlertCircle size={16} strokeWidth={1.5} />
              <span>{error}</span>
            </div>
          )}

          {live.status === 'cancelled' && (
            <div className="notice" role="status">
              <Info size={16} strokeWidth={1.5} />
              <span>
                The run was stopped. {runId && <Link to={paths.run(project.slug, runId)}>See what finished before that</Link>}
              </span>
            </div>
          )}

          {result && (
            <section className="card result-card" aria-live="polite">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                  <span style={{ fontWeight: 500 }}>
                    {failing ? `${failing} failing test${failing === 1 ? '' : 's'}` : 'The API follows its contract'}
                  </span>
                  <span className="mono muted" style={{ fontSize: '12px' }}>
                    {result.run_uuid}
                  </span>
                </div>
                <div className="secondary" style={{ fontSize: '13px', marginTop: '4px' }}>
                  <span className="num">
                    {result.passed_tests} of {result.total_tests}
                  </span>{' '}
                  passed
                  {coverage && (
                    <>
                      {' '}
                      · <span className="num">{coverage.tested} of {coverage.total}</span> contract rules tested
                    </>
                  )}
                </div>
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
