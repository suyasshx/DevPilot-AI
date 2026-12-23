import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router';
import { RotateCcw, ExternalLink, Download, Search, AlertCircle, Info, Loader2, Square } from 'lucide-react';
import { TestResult, TestRun } from '../types/api';
import { api } from '../services/api';
import { useWorkspace } from '../state/workspace';
import { useToast } from '../lib/toast';
import { useHotkeys } from '../lib/hotkeys';
import { paths } from '../lib/paths';
import { Skeleton, PageSkeleton } from '../components/Skeleton';
import { isFinished, useRunStream } from '../lib/useRunStream';
import { TestInspector } from '../components/TestInspector';
import { CoverageBar, CoverageView } from '../components/CoverageView';
import { CredentialDialog } from '../components/CredentialDialog';
import { LiveCells } from '../components/LiveCells';
import { ResultStatus, RunCells, StatusCodes, TAXONOMY_COLORS, TAXONOMY_LABELS, formatMs, resultLabel, resultTone, runLabel } from '../components/ui';

const FILTERS: { id: string; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'passed', label: 'Passed' },
  { id: 'failed', label: 'Failed' },
  { id: 'error', label: 'Errors' },
  { id: 'contract_violation', label: 'Contract violations' },
];
const TAXONOMY_ORDER = ['none', 'contract_violation', 'execution_error', 'invalid_test', 'generation_error', 'infrastructure_failure'];

export const matchesFilter = (r: TestResult, f: string) =>
  f === 'all' ||
  (f === 'passed' && r.status === 'passed') ||
  (f === 'failed' && r.status === 'failed') ||
  (f === 'error' && r.status === 'error') ||
  (f === 'contract_violation' && r.failure_category === 'contract_violation');

export default function RunsPage() {
  const { project, runs, loading, refresh } = useWorkspace();
  const { runId, testCode } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const notify = useToast();

  const filter = FILTERS.some((f) => f.id === params.get('filter')) ? (params.get('filter') as string) : 'all';
  const query = params.get('q') || '';
  const showCoverage = params.get('view') === 'coverage';
  const setParam = (key: string, value: string, fallback: string) => {
    const next = new URLSearchParams(params);
    if (value === fallback) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };

  const [detail, setDetail] = useState<{ run: TestRun; results: TestResult[] } | null>(null);
  const [loadingRun, setLoadingRun] = useState(false);
  const [missing, setMissing] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [rerunning, setRerunning] = useState(false);
  const [askCredential, setAskCredential] = useState(false);
  const [reload, setReload] = useState(0);
  const rowRefs = useRef<(HTMLAnchorElement | null)[]>([]);

  useEffect(() => {
    if (!project || !runId) return;
    let cancelled = false;
    setLoadingRun(true);
    setMissing(false);
    Promise.all([api.getRunDetail(project.id, runId), api.getRunResults(project.id, runId)])
      .then(([run, res]) => {
        if (!cancelled) setDetail({ run, results: res });
      })
      .catch(() => {
        if (!cancelled) setMissing(true);
      })
      .finally(() => {
        if (!cancelled) setLoadingRun(false);
      });
    return () => {
      cancelled = true;
    };
  }, [project, runId, reload]);

  // A run still in progress (started here, or in another tab) is followed until it ends.
  const inProgress = detail && !loadingRun && (detail.run.run_uuid === runId || detail.run.id === runId) && !isFinished(detail.run.status);
  const live = useRunStream(project?.id, inProgress ? detail.run.id : null, () => {
    refresh();
    setReload((n) => n + 1);
  });

  const results = useMemo(() => detail?.results ?? [], [detail]);
  const visible = useMemo(() => {
    const q = query.toLowerCase();
    return results.filter(
      (r) =>
        matchesFilter(r, filter) &&
        [r.test_id_code, r.test_name, resultLabel(r), `${r.method ?? ''} ${r.path ?? ''}`].some((text) => text.toLowerCase().includes(q))
    );
  }, [results, filter, query]);

  const slug = project?.slug ?? '';
  const inspected = testCode ? results.find((r) => r.test_id_code === testCode) ?? null : null;
  const openTest = (r: TestResult) => runId && navigate({ pathname: paths.test(slug, runId, r.test_id_code), search: params.toString() });
  const closeTest = () => runId && navigate({ pathname: paths.run(slug, runId), search: params.toString() });

  // When the inspector closes, put focus back on that test's row, even if the inspector
  // was opened from a link (so there is no button to return to).
  const lastInspected = useRef<string | null>(null);
  useEffect(() => {
    if (testCode) {
      lastInspected.current = testCode;
      return;
    }
    const code = lastInspected.current;
    if (!code) return;
    lastInspected.current = null;
    const i = visible.findIndex((r) => r.test_id_code === code);
    if (i >= 0) {
      setCursor(i);
      // Skip if another dialog (e.g. the palette) opened meanwhile: never pull focus out of it.
      requestAnimationFrame(() => {
        if (!document.querySelector('[aria-modal="true"]')) rowRefs.current[i]?.focus();
      });
    }
  }, [testCode, visible]);

  const moveCursor = (step: number) => {
    if (!visible.length) return;
    const next = Math.min(visible.length - 1, Math.max(0, cursor + step));
    setCursor(next);
    rowRefs.current[next]?.focus();
  };
  useHotkeys({ j: () => moveCursor(1), k: () => moveCursor(-1) }, !inspected && visible.length > 0);

  if (!project || loading) return <PageSkeleton />;
  if (!runId) {
    return runs.length ? <Navigate to={paths.run(slug, runs[0].run_uuid)} replace /> : <EmptyRuns slug={slug} />;
  }

  const run = detail?.run;
  const taxonomy: Record<string, number> = run?.summary_metrics?.taxonomy_breakdown || {};
  const taxTotal = Object.values(taxonomy).reduce((a, b) => a + (b || 0), 0) || run?.total_tests || 1;
  const metrics = run?.summary_metrics;
  const coverage = metrics?.coverage;
  const manyEndpoints = (metrics?.scope?.endpoints.length ?? 1) > 1;
  const skipped = metrics?.skipped_tests ?? [];
  const skippedEndpoints = metrics?.skipped_endpoints ?? [];
  const present = TAXONOMY_ORDER.filter((k) => (taxonomy[k] || 0) > 0);

  const openReport = (mode: 'view' | 'download') =>
    api.openReport(project.id, runId, mode).catch((e: Error) => notify(e.message || 'The report could not be opened', 'error'));

  const rerun = async (credential?: string) => {
    setRerunning(true);
    setAskCredential(false);
    try {
      const started = await api.startRerun(project.id, runId, credential);
      await refresh();
      navigate(paths.run(slug, started.run_uuid));
    } catch (e) {
      const message = e instanceof Error ? e.message : 'The rerun could not be started';
      if (metrics?.used_credential && !credential && /credential/i.test(message)) setAskCredential(true);
      else notify(message, 'error');
    } finally {
      setRerunning(false);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 tabIndex={-1}>Runs</h1>
          <p className="lead">Every test the agent ran, with the request it sent, what came back, and why it failed.</p>
        </div>
        <div className="actions">
          <button type="button" id="btn-view-report-html" onClick={() => openReport('view')} className="btn btn-secondary">
            <ExternalLink size={16} strokeWidth={1.5} />
            Open report
          </button>
          <button type="button" id="btn-download-report-html" onClick={() => openReport('download')} className="btn btn-ghost">
            <Download size={16} strokeWidth={1.5} />
            Download
          </button>
          <button id="btn-trigger-rerun" onClick={() => rerun()} disabled={rerunning || !!inProgress} className="btn btn-primary">
            <RotateCcw size={16} strokeWidth={1.5} className={rerunning ? 'spin' : ''} />
            {rerunning ? 'Rerunning' : 'Rerun'}
          </button>
        </div>
      </header>

      <div className="grid-runs">
        <nav className="card card-flush" aria-labelledby="history-title">
          <div className="card-header" style={{ padding: '16px 16px 0', marginBottom: '8px' }}>
            <h2 id="history-title" className="card-title">
              History
            </h2>
            <span className="mono muted" style={{ fontSize: '12px' }}>
              {runs.length}
            </span>
          </div>
          <ul className="run-history">
            {runs.map((r) => {
              const current = r.run_uuid === runId || r.id === runId;
              return (
                <li key={r.id}>
                  <Link
                    id={`run-item-${r.id}`}
                    to={{ pathname: paths.run(slug, r.run_uuid), search: params.toString() }}
                    className={`nav-item run-item${current ? ' active' : ''}`}
                    aria-current={current ? 'page' : undefined}
                  >
                    <span className="run-item-top">
                      <span className="mono run-item-name">{runLabel(r)}</span>
                      <span className="num">{isFinished(r.status) ? `${r.pass_rate_pct}%` : ''}</span>
                    </span>
                    <RunCells run={r} />
                    <span className="muted run-item-meta">
                      {isFinished(r.status) ? `${r.total_tests} tests` : ''}
                      {r.duration_seconds ? ` · ${r.duration_seconds.toFixed(1)} s` : ''}
                      {r.parent_run_id ? ' · rerun' : ''}
                      {r.status !== 'completed' ? `${isFinished(r.status) ? ' · ' : ''}${r.status}` : ''}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '24px', minWidth: 0 }}>
          {missing ? (
            <div className="card empty">
              This run does not exist in this project. <Link to={paths.runs(slug)}>See all runs</Link>
            </div>
          ) : !run || loadingRun ? (
            <section className="card" aria-busy="true">
              <Skeleton width={120} height={12} />
              <div style={{ height: 12 }} />
              <Skeleton width={96} height={40} />
              <div style={{ height: 24 }} />
              <Skeleton height={32} width={200} />
              <div style={{ height: 24 }} />
              <Skeleton height={8} />
            </section>
          ) : inProgress ? (
            <section className="card" aria-label="Run in progress" aria-busy="true">
              <div className="card-header">
                <div>
                  <h2 className="card-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <Loader2 size={16} strokeWidth={1.5} className="spin" />
                    {live.endpoint ? `Testing ${live.endpoint.method} ${live.endpoint.path}` : run.status === 'queued' ? 'Waiting to start' : 'Running'}
                  </h2>
                  {live.endpoint && live.endpoint.count > 1 && (
                    <p className="card-subtitle num">
                      Endpoint {live.endpoint.index} of {live.endpoint.count}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => api.cancelRun(project.id, run.id).catch((e: Error) => notify(e.message, 'error'))}
                >
                  <Square size={12} strokeWidth={1.5} />
                  Stop
                </button>
              </div>
              <LiveCells results={live.results} />
              <p className="secondary" style={{ fontSize: '13px' }}>
                {live.lines[live.lines.length - 1]?.replace(/^\[[A-Z-]+\]\s?/, '') || 'Results appear here when the run ends.'}
              </p>
            </section>
          ) : run.status !== 'completed' && results.length === 0 ? (
            <div className={`notice ${run.status === 'failed' ? 'notice-error' : ''}`}>
              {run.status === 'failed' ? <AlertCircle size={16} strokeWidth={1.5} /> : <Info size={16} strokeWidth={1.5} />}
              <span>
                {run.status === 'failed' ? 'This run failed. ' : 'This run was stopped before any test finished. '}
                {run.status === 'failed' && run.recent_logs?.[run.recent_logs.length - 1]?.message.replace(/^\[[A-Z]+\]\s?/, '')}
              </span>
            </div>
          ) : (
            <section className="card" aria-label={`Summary of ${run.run_uuid}`}>
              <div className="run-title">
                <h2 className="mono">{runLabel(run)}</h2>
                <span className="mono muted">{run.run_uuid}</span>
              </div>
              <div className="figures">
                <div>
                  <div className="stat-label">Pass rate</div>
                  <div className="stat-value big">
                    {run.pass_rate_pct}
                    <small>%</small>
                  </div>
                  <div className="stat-meta">
                    {run.passed_tests} of {run.total_tests} tests passed
                  </div>
                </div>
                <div>
                  <div className="stat-label">Failing</div>
                  <div className="stat-value">{run.failed_tests + run.error_tests}</div>
                  <div className="stat-meta">
                    {run.failed_tests} failed · {run.error_tests} errors
                  </div>
                </div>
                <div>
                  <div className="stat-label">Average latency</div>
                  <div className="stat-value">
                    {(run.evaluation?.avg_latency_ms ?? 0).toFixed(1)}
                    <small>ms</small>
                  </div>
                  <div className="stat-meta">p95 {formatMs(run.evaluation?.p95_latency_ms)}</div>
                </div>
                {coverage ? (
                  <div>
                    <div className="stat-label">Contract coverage</div>
                    <div className="stat-value">
                      {coverage.percent}
                      <small>%</small>
                    </div>
                    <div className="stat-meta">
                      {coverage.tested} of {coverage.total} rules tested
                    </div>
                    <CoverageBar {...coverage} />
                  </div>
                ) : (
                  <div>
                    <div className="stat-label">Contract compliance</div>
                    <div className="stat-value">
                      {run.evaluation?.contract_compliance_rate ?? '–'}
                      <small>%</small>
                    </div>
                    <div className="stat-meta">Responses with no contract violation</div>
                  </div>
                )}
              </div>

              <div style={{ marginTop: '24px' }}>
                <div className="section-label" style={{ marginBottom: '8px' }}>
                  Each test
                </div>
                {results.length > 60 ? (
                  // Too many to be comfortable targets: a picture here, links in the table below.
                  <div className="cells" role="img" aria-label={`${run.passed_tests} of ${run.total_tests} tests passed`}>
                    {results.map((r) => (
                      <span key={r.id} className={`cell ${resultTone(r)}`} title={`${r.test_name}: ${resultLabel(r)}`} />
                    ))}
                  </div>
                ) : (
                  <div className="cells lg">
                    {results.map((r) => (
                      <Link
                        key={r.id}
                        to={{ pathname: paths.test(slug, runId, r.test_id_code), search: params.toString() }}
                        className={`cell ${resultTone(r) === 'neutral' ? '' : resultTone(r)}`}
                        title={`${r.test_id_code}: ${resultLabel(r)}`}
                        aria-label={`${r.test_id_code}: ${resultLabel(r)}`}
                      />
                    ))}
                  </div>
                )}
              </div>

              <div style={{ marginTop: '24px' }}>
                <div className="section-label" style={{ marginBottom: '8px' }}>
                  Outcome by failure type
                </div>
                <div className="share-bar" role="img" aria-label={present.map((k) => `${TAXONOMY_LABELS[k]} ${taxonomy[k]}`).join(', ')}>
                  {present.map((k) => (
                    <span key={k} style={{ width: `${((taxonomy[k] || 0) / taxTotal) * 100}%`, background: TAXONOMY_COLORS[k] }} />
                  ))}
                </div>
                <div className="legend" style={{ marginTop: '12px' }}>
                  {present.map((k) => (
                    <span key={k}>
                      <i style={{ background: TAXONOMY_COLORS[k] }} />
                      {TAXONOMY_LABELS[k]} <b>{taxonomy[k]}</b>
                    </span>
                  ))}
                </div>
              </div>

              {(skipped.length > 0 || skippedEndpoints.length > 0) && (
                <details className="skipped">
                  <summary>
                    Not counted:{' '}
                    {[
                      skipped.length > 0 && `${skipped.length} inconclusive test${skipped.length === 1 ? '' : 's'}`,
                      skippedEndpoints.length > 0 && `${skippedEndpoints.length} endpoint${skippedEndpoints.length === 1 ? '' : 's'}`,
                    ]
                      .filter(Boolean)
                      .join(' and ')}
                  </summary>
                  <ul>
                    {skippedEndpoints.map((e) => (
                      <li key={`${e.method} ${e.path}`}>
                        <span className="mono">
                          {e.method} {e.path}
                        </span>
                        <span className="muted">{e.reason}</span>
                      </li>
                    ))}
                    {skipped.map((t, i) => (
                      <li key={i}>
                        <span>{t.name}</span>
                        <span className="muted">{t.reason}</span>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </section>
          )}

          {!missing && !inProgress && coverage?.endpoints && (
            <div className="seg view-switch" role="group" aria-label="What to show">
              <button type="button" id="btn-view-tests" aria-pressed={!showCoverage} className={showCoverage ? '' : 'active'} onClick={() => setParam('view', '', '')}>
                Tests
                <span className="count">{results.length}</span>
              </button>
              <button type="button" id="btn-view-coverage" aria-pressed={showCoverage} className={showCoverage ? 'active' : ''} onClick={() => setParam('view', 'coverage', '')}>
                Contract coverage
                <span className="count">{coverage.percent}%</span>
              </button>
            </div>
          )}

          {!missing && !inProgress && showCoverage && coverage?.endpoints && (
            <section className="card card-flush" aria-label="Contract coverage">
              <CoverageView key={runId} endpoints={coverage.endpoints} />
            </section>
          )}

          {!missing && !inProgress && !(showCoverage && coverage?.endpoints) && (
            <section className="card" aria-label="Test results">
              <div className="card-header">
                <div className="seg" role="group" aria-label="Filter results">
                  {FILTERS.map((f) => (
                    <button
                      key={f.id}
                      id={`btn-filter-${f.id}`}
                      type="button"
                      aria-pressed={filter === f.id}
                      className={filter === f.id ? 'active' : ''}
                      onClick={() => {
                        setParam('filter', f.id, 'all');
                        setCursor(0);
                      }}
                    >
                      {f.label}
                      <span className="count">{results.filter((r) => matchesFilter(r, f.id)).length}</span>
                    </button>
                  ))}
                </div>
                <div className="input-icon" style={{ width: '220px' }}>
                  <Search size={14} strokeWidth={1.5} />
                  <input
                    id="input-search-results"
                    type="search"
                    className="input"
                    placeholder="Search"
                    aria-label="Search tests"
                    value={query}
                    onChange={(e) => setParam('q', e.target.value, '')}
                  />
                </div>
              </div>

              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Test</th>
                      <th scope="col">Result</th>
                      <th scope="col">Status code</th>
                      <th scope="col" className="right">
                        Latency
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((r, i) => (
                      <tr key={r.id} className={`row-link${i === cursor ? ' cursor' : ''}${r.test_id_code === testCode ? ' selected' : ''}`}>
                        <td style={{ minWidth: '220px' }}>
                          <Link
                            ref={(el) => {
                              rowRefs.current[i] = el;
                            }}
                            id={`btn-inspect-result-${r.id}`}
                            to={{ pathname: paths.test(slug, runId, r.test_id_code), search: params.toString() }}
                            onFocus={() => setCursor(i)}
                            className="row-anchor"
                          >
                            <span className="test-name">{r.test_name}</span>
                          </Link>
                          <div className="muted" style={{ fontSize: '12px', marginTop: '2px' }}>
                            <span className="mono">{manyEndpoints ? `${r.method} ${r.path}` : r.test_id_code}</span> · {r.category}
                          </div>
                        </td>
                        <td>
                          <ResultStatus result={r} />
                        </td>
                        <td>
                          <StatusCodes result={r} />
                        </td>
                        <td className="right mono num" style={{ whiteSpace: 'nowrap' }}>
                          {formatMs(r.response_time_ms)}
                        </td>
                      </tr>
                    ))}
                    {!loadingRun && visible.length === 0 && (
                      <tr>
                        <td colSpan={4} className="empty">
                          No tests match this filter
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {visible.length > 0 && (
                <p className="table-hint" aria-hidden="true">
                  <kbd>J</kbd> <kbd>K</kbd> to move, <kbd>Enter</kbd> to inspect
                </p>
              )}
            </section>
          )}
        </div>
      </div>

      {askCredential && <CredentialDialog onClose={() => setAskCredential(false)} onSubmit={rerun} />}

      {inspected && (
        <TestInspector
          result={inspected}
          position={visible.indexOf(inspected)}
          total={visible.length}
          onPrev={() => {
            const i = visible.indexOf(inspected);
            if (i > 0) openTest(visible[i - 1]);
          }}
          onNext={() => {
            const i = visible.indexOf(inspected);
            if (i >= 0 && i < visible.length - 1) openTest(visible[i + 1]);
          }}
          onClose={closeTest}
        />
      )}
    </div>
  );
}

const EmptyRuns: React.FC<{ slug: string }> = ({ slug }) => (
  <div className="page">
    <header className="page-header">
      <div>
        <h1 tabIndex={-1}>Runs</h1>
        <p className="lead">Every test the agent ran, with the request it sent, what came back, and why it failed.</p>
      </div>
    </header>
    <div className="card empty">
      No runs yet. <Link to={paths.runAgent(slug)}>Run the agent</Link> and the results show up here.
    </div>
  </div>
);
