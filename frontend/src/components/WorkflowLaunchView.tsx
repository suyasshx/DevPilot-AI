import React, { useEffect, useState } from 'react';
import { Play, Loader2, Check, ExternalLink, ArrowRight, Info, AlertCircle } from 'lucide-react';
import { Project, ApiEndpoint } from '../types/api';
import { api } from '../services/api';
import { REPLAY } from '../services/replay';

interface WorkflowLaunchViewProps {
  project: Project;
  endpoints: ApiEndpoint[];
  selectedEndpoint: ApiEndpoint | null;
  onSelectEndpoint: (ep: ApiEndpoint) => void;
  onRunFinished: (runId: string) => void;
  /** Pre-filled target (the bundled sample API in demo mode). */
  defaultTargetBaseUrl?: string | null;
}

const CATEGORIES = ['positive', 'negative', 'boundary', 'security', 'regression'];

const STAGES = [
  'Read the endpoint contract',
  'Retrieve rules and past bugs',
  'Write test cases',
  'Check tests against the contract',
  'Send requests to the API',
  'Classify every failure',
];

/** Splits "[STAGE] message" log lines into tag and message. */
function splitLog(line: string): { tag: string; msg: string } {
  const m = line.match(/^\[([A-Z_-]+)\]\s?(.*)$/);
  return m ? { tag: m[1].toLowerCase(), msg: m[2] } : { tag: '', msg: line };
}

export const WorkflowLaunchView: React.FC<WorkflowLaunchViewProps> = ({
  project,
  endpoints,
  selectedEndpoint,
  onSelectEndpoint,
  onRunFinished,
  defaultTargetBaseUrl,
}) => {
  const [targetBaseUrl, setTargetBaseUrl] = useState(defaultTargetBaseUrl || 'http://localhost:8000');
  useEffect(() => {
    if (defaultTargetBaseUrl) setTargetBaseUrl(defaultTargetBaseUrl);
  }, [defaultTargetBaseUrl]);
  const [objective, setObjective] = useState(
    'Test boundaries, reject invalid payloads, and look for defects the contract does not allow.'
  );
  const [selectedCategories, setSelectedCategories] = useState<string[]>(CATEGORIES);
  const [authToken, setAuthToken] = useState('');
  const maxRepairs = 2;

  const [executing, setExecuting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [liveLogs, setLiveLogs] = useState<string[]>([]);
  const [executionResult, setExecutionResult] = useState<any | null>(null);

  // The static replay can only play back the recorded run, so its settings are fixed.
  const locked = executing || REPLAY;

  const toggleCategory = (cat: string) => {
    if (locked) return;
    if (selectedCategories.includes(cat)) {
      if (selectedCategories.length > 1) setSelectedCategories(selectedCategories.filter((c) => c !== cat));
    } else {
      setSelectedCategories([...selectedCategories, cat]);
    }
  };

  const handleLaunch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedEndpoint) return;
    setExecuting(true);
    setError(null);
    setExecutionResult(null);
    setLiveLogs([
      `[LAUNCH] ${selectedEndpoint.method} ${selectedEndpoint.path}`,
      `[CONFIG] Target ${targetBaseUrl}`,
      `[CONFIG] Instructions: ${objective}`,
    ]);
    try {
      const result = await api.launchWorkflow(project.id, {
        endpoint_id: selectedEndpoint.id,
        target_base_url: targetBaseUrl,
        testing_objective: objective,
        categories: selectedCategories,
        auth_token_override: authToken.trim() || undefined,
        max_repair_attempts: maxRepairs,
      });
      setExecutionResult(result);
      setLiveLogs(result.execution_logs || []);
    } catch (err: any) {
      setError(err.message || 'The run failed');
      setLiveLogs((prev) => [...prev, `[ERROR] Run stopped: ${err.message}`]);
    } finally {
      setExecuting(false);
    }
  };

  const done = Boolean(executionResult);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Run the agent</h1>
          <p className="lead">
            Pick an endpoint. The agent reads its contract, retrieves related rules and bug reports, writes tests, checks
            them against the contract, sends them to your API and labels each failure.
          </p>
        </div>
      </header>

      <div className="grid-launch">
        <section className="card">
          <form onSubmit={handleLaunch} style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div className="field">
              <label htmlFor="select-target-endpoint" className="field-label">
                Endpoint
              </label>
              <select
                id="select-target-endpoint"
                className="select"
                value={selectedEndpoint?.id || ''}
                onChange={(e) => {
                  const ep = endpoints.find((item) => item.id === e.target.value);
                  if (ep) onSelectEndpoint(ep);
                }}
                required
                disabled={executing}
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
                  This replays a real recorded run against the bundled sample API, so the settings below are fixed. Open the
                  live demo to change them.
                </span>
              </div>
            )}

            <div className="field">
              <label htmlFor="input-target-base-url" className="field-label">
                Target base URL
              </label>
              <input
                id="input-target-base-url"
                type="text"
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

            <div className="field">
              <span className="field-label">Test types</span>
              <div className="chips" role="group" aria-label="Test types">
                {CATEGORIES.map((cat) => {
                  const on = selectedCategories.includes(cat);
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
            </div>

            <div className="field">
              <label htmlFor="input-auth-token" className="field-label">
                Bearer token <span className="muted" style={{ fontWeight: 400 }}>optional</span>
              </label>
              <input
                id="input-auth-token"
                type="password"
                className="input mono"
                style={{ fontSize: '13px' }}
                placeholder={
                  defaultTargetBaseUrl && targetBaseUrl === defaultTargetBaseUrl
                    ? 'Not needed for the demo API'
                    : 'For protected endpoints'
                }
                value={authToken}
                onChange={(e) => setAuthToken(e.target.value)}
                disabled={locked}
              />
            </div>

            <button
              id="btn-trigger-workflow"
              type="submit"
              className="btn btn-primary btn-lg btn-block"
              disabled={executing || !selectedEndpoint}
            >
              {executing ? (
                <>
                  <Loader2 size={16} strokeWidth={1.5} className="spin" />
                  Running
                </>
              ) : (
                <>
                  <Play size={16} strokeWidth={1.5} />
                  Run agent
                </>
              )}
            </button>
          </form>
        </section>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
          <section className="card" aria-label="Pipeline">
            <div className="steps">
              {STAGES.map((label, i) => (
                <div key={label} className={`step${done ? ' done' : ''}`}>
                  <span className="step-mark">
                    {done ? <Check size={12} strokeWidth={2} /> : executing ? <Loader2 size={12} strokeWidth={1.5} className="spin" /> : i + 1}
                  </span>
                  {label}
                </div>
              ))}
            </div>
          </section>

          <section className="terminal" aria-label="Agent log">
            <div className="terminal-head">
              <span>Agent log</span>
              <span className="mono muted" style={{ fontSize: '12px' }}>
                {liveLogs.length} lines
              </span>
            </div>
            <div id="terminal-log-output" className="terminal-body">
              {liveLogs.length === 0 ? (
                <div className="muted">The log appears here while the agent runs</div>
              ) : (
                liveLogs.map((line, idx) => {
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

          {executionResult && (
            <section className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '16px', flexWrap: 'wrap' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  <span style={{ fontWeight: 500 }}>Run finished</span>
                  <span className="mono muted" style={{ fontSize: '12px' }}>
                    {executionResult.run_uuid}
                  </span>
                </div>
                <div className="secondary" style={{ fontSize: '13px', marginTop: '4px' }}>
                  <span className="num">{executionResult.total_tests_generated}</span> written ·{' '}
                  <span className="num">{executionResult.total_tests_executed}</span> run ·{' '}
                  <span className="num">{executionResult.metrics?.pass_rate}%</span> passed
                </div>
              </div>
              <div className="actions">
                <button
                  type="button"
                  onClick={() => api.openReport(project.id, executionResult.run_uuid, 'view').catch((e) => alert(e.message))}
                  className="btn btn-secondary"
                >
                  <ExternalLink size={16} strokeWidth={1.5} />
                  Open report
                </button>
                <button onClick={() => onRunFinished(executionResult.run_uuid)} className="btn btn-primary">
                  See results
                  <ArrowRight size={16} strokeWidth={1.5} />
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
};
