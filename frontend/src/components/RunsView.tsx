import React, { useState, useEffect } from 'react';
import { RotateCcw, ExternalLink, Download, Search, X, AlertCircle, Check } from 'lucide-react';
import { Project, TestRun, TestResult } from '../types/api';
import { api } from '../services/api';
import {
  ResultStatus,
  RunCells,
  StatusCodes,
  TAXONOMY_COLORS,
  TAXONOMY_LABELS,
  formatMs,
  resultLabel,
  resultTone,
} from './ui';

interface RunsViewProps {
  project: Project;
  runs: TestRun[];
  initialRunId?: string | null;
  onRefreshRuns: () => void;
}

const FILTERS: { id: string; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'passed', label: 'Passed' },
  { id: 'failed', label: 'Failed' },
  { id: 'error', label: 'Errors' },
  { id: 'contract_violation', label: 'Contract violations' },
];

const TAXONOMY_ORDER = ['none', 'contract_violation', 'execution_error', 'invalid_test', 'generation_error', 'infrastructure_failure'];

export const RunsView: React.FC<RunsViewProps> = ({ project, runs, initialRunId, onRefreshRuns }) => {
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId || (runs.length > 0 ? runs[0].id : null));
  const [runDetail, setRunDetail] = useState<TestRun | null>(null);
  const [results, setResults] = useState<TestResult[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [inspected, setInspected] = useState<TestResult | null>(null);
  const [rerunning, setRerunning] = useState(false);
  const [rerunError, setRerunError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedRunId) return;
    loadRunDetails(selectedRunId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedRunId, project.id]);

  const loadRunDetails = async (runId: string) => {
    try {
      const detail = await api.getRunDetail(project.id, runId);
      setRunDetail(detail);
      const res = await api.getRunResults(project.id, runId);
      setResults(res.items || []);
    } catch (err) {
      console.error('Failed to load run details:', err);
    }
  };

  const handleRerun = async () => {
    if (!selectedRunId) return;
    setRerunning(true);
    setRerunError(null);
    try {
      const newRun = await api.rerunRun(project.id, selectedRunId, false);
      onRefreshRuns();
      setSelectedRunId(newRun.id);
    } catch (err: any) {
      setRerunError(err.message || 'The rerun could not be started');
    } finally {
      setRerunning(false);
    }
  };

  const matchesFilter = (r: TestResult, f: string) =>
    f === 'all' ||
    (f === 'passed' && r.status === 'passed') ||
    (f === 'failed' && r.status === 'failed') ||
    (f === 'error' && r.status === 'error') ||
    (f === 'contract_violation' && r.failure_category === 'contract_violation');

  const q = searchQuery.toLowerCase();
  const filteredResults = results.filter(
    (r) =>
      matchesFilter(r, statusFilter) &&
      (r.test_id_code.toLowerCase().includes(q) || r.test_name.toLowerCase().includes(q) || r.failure_category.toLowerCase().includes(q))
  );

  const taxonomy: Record<string, number> = runDetail?.summary_metrics?.taxonomy_breakdown || {};
  const taxTotal = Object.values(taxonomy).reduce((a, b) => a + (b || 0), 0) || runDetail?.total_tests || 1;
  const present = TAXONOMY_ORDER.filter((k) => (taxonomy[k] || 0) > 0);
  const failing = runDetail ? runDetail.failed_tests + runDetail.error_tests : 0;

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Runs</h1>
          <p className="lead">Every test the agent ran, with the request it sent, what came back, and why it failed.</p>
        </div>
        {selectedRunId && (
          <div className="actions">
            <button
              type="button"
              id="btn-view-report-html"
              onClick={() => api.openReport(project.id, selectedRunId, 'view').catch((e) => alert(e.message))}
              className="btn btn-secondary"
            >
              <ExternalLink size={16} strokeWidth={1.5} />
              Open report
            </button>
            <button
              type="button"
              id="btn-download-report-html"
              onClick={() => api.openReport(project.id, selectedRunId, 'download').catch((e) => alert(e.message))}
              className="btn btn-ghost"
              title="Download the HTML report"
            >
              <Download size={16} strokeWidth={1.5} />
              Download
            </button>
            <button id="btn-trigger-rerun" onClick={handleRerun} disabled={rerunning} className="btn btn-primary">
              <RotateCcw size={16} strokeWidth={1.5} className={rerunning ? 'spin' : ''} />
              {rerunning ? 'Rerunning' : 'Rerun'}
            </button>
          </div>
        )}
      </header>

      {rerunError && (
        <div className="notice notice-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} />
          <span>{rerunError}</span>
        </div>
      )}

      <div className="grid-runs">
        <section className="card card-flush" aria-label="Run history">
          <div className="card-header" style={{ padding: '16px 16px 0', marginBottom: '8px' }}>
            <h2 className="card-title">History</h2>
            <span className="mono muted" style={{ fontSize: '12px' }}>
              {runs.length}
            </span>
          </div>
          {runs.length === 0 ? (
            <div className="empty">No runs yet. Start one from Run agent</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '2px', padding: '0 8px 8px', maxHeight: '760px', overflowY: 'auto' }}>
              {runs.map((r) => {
                const isSelected = r.id === selectedRunId || r.run_uuid === selectedRunId;
                return (
                  <button
                    key={r.id}
                    id={`run-item-${r.id}`}
                    type="button"
                    onClick={() => setSelectedRunId(r.id)}
                    className={`nav-item${isSelected ? ' active' : ''}`}
                    style={{ height: 'auto', padding: '10px 12px', flexDirection: 'column', alignItems: 'stretch', gap: '8px' }}
                  >
                    <span style={{ display: 'flex', justifyContent: 'space-between', gap: '8px' }}>
                      <span className="mono" style={{ fontSize: '13px', color: 'var(--text-primary)' }}>
                        {r.run_uuid}
                      </span>
                      <span className="num" style={{ fontSize: '13px' }}>
                        {r.pass_rate_pct}%
                      </span>
                    </span>
                    <RunCells run={r} />
                    <span className="muted" style={{ fontSize: '12px', lineHeight: '16px' }}>
                      {r.total_tests} tests
                      {r.duration_seconds ? ` · ${r.duration_seconds.toFixed(1)} s` : ''}
                      {r.parent_run_id ? ' · rerun' : ''}
                      {r.status !== 'completed' ? ` · ${r.status}` : ''}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {runDetail ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px', minWidth: 0 }}>
            {/* Readout: the run at a glance */}
            <section className="card" aria-label="Run summary">
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '40px', alignItems: 'flex-start' }}>
                <div>
                  <div className="stat-label">Pass rate</div>
                  <div className="stat-value" style={{ fontSize: '40px', lineHeight: '44px' }}>
                    {runDetail.pass_rate_pct}
                    <small>%</small>
                  </div>
                  <div className="stat-meta">
                    {runDetail.passed_tests} of {runDetail.total_tests} tests passed
                  </div>
                </div>
                <div>
                  <div className="stat-label">Failing</div>
                  <div className="stat-value">{failing}</div>
                  <div className="stat-meta">
                    {runDetail.failed_tests} failed · {runDetail.error_tests} errors
                  </div>
                </div>
                <div>
                  <div className="stat-label">Average latency</div>
                  <div className="stat-value">
                    {(runDetail.evaluation?.avg_latency_ms ?? 0).toFixed(1)}
                    <small>ms</small>
                  </div>
                  <div className="stat-meta">p95 {formatMs(runDetail.evaluation?.p95_latency_ms)}</div>
                </div>
                <div>
                  <div className="stat-label">Contract compliance</div>
                  <div className="stat-value">
                    {runDetail.evaluation?.contract_compliance_rate ?? 100}
                    <small>%</small>
                  </div>
                  <div className="stat-meta">Responses with no contract violation</div>
                </div>
              </div>

              <div style={{ marginTop: '24px' }}>
                <div className="section-label" style={{ marginBottom: '8px' }}>
                  Each test
                </div>
                <div className="cells lg">
                  {results.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      className={`cell ${resultTone(r) === 'neutral' ? '' : resultTone(r)}`}
                      title={`${r.test_id_code}: ${resultLabel(r)}`}
                      aria-label={`${r.test_id_code}: ${resultLabel(r)}`}
                      onClick={() => setInspected(r)}
                      style={{ border: 'none', cursor: 'pointer' }}
                    />
                  ))}
                </div>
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
            </section>

            <section className="card" aria-label="Test results">
              <div className="card-header">
                <div className="seg" role="tablist" aria-label="Filter results">
                  {FILTERS.map((f) => (
                    <button
                      key={f.id}
                      id={`btn-filter-${f.id}`}
                      role="tab"
                      aria-selected={statusFilter === f.id}
                      className={statusFilter === f.id ? 'active' : ''}
                      onClick={() => setStatusFilter(f.id)}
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
                    type="text"
                    className="input"
                    placeholder="Search"
                    aria-label="Search results"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                </div>
              </div>

              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Test</th>
                      <th>Result</th>
                      <th>Status code</th>
                      <th className="right">Latency</th>
                      <th aria-label="Actions" />
                    </tr>
                  </thead>
                  <tbody>
                    {filteredResults.map((r) => (
                      <tr key={r.id}>
                        <td style={{ minWidth: '200px' }}>
                          <div style={{ color: 'var(--text-primary)' }}>{r.test_name}</div>
                          <div className="muted" style={{ fontSize: '12px', marginTop: '2px' }}>
                            <span className="mono">{r.test_id_code}</span> · {r.category}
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
                        <td className="right">
                          <button id={`btn-inspect-result-${r.id}`} onClick={() => setInspected(r)} className="btn btn-ghost btn-sm">
                            Inspect
                          </button>
                        </td>
                      </tr>
                    ))}
                    {filteredResults.length === 0 && (
                      <tr>
                        <td colSpan={5} className="empty">
                          No tests match this filter
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        ) : (
          <div className="card empty">Select a run to see its tests</div>
        )}
      </div>

      {inspected && (
        <div className="modal-backdrop" onClick={() => setInspected(null)}>
          <div
            className="modal modal-wide"
            role="dialog"
            aria-modal="true"
            aria-labelledby="inspect-title"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <div style={{ minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '16px', marginBottom: '8px', flexWrap: 'wrap' }}>
                  <span className="mono muted" style={{ fontSize: '12px' }}>
                    {inspected.test_id_code}
                  </span>
                  <ResultStatus result={inspected} />
                  <StatusCodes result={inspected} />
                </div>
                <h2 id="inspect-title">{inspected.test_name}</h2>
              </div>
              <button id="btn-close-inspect-modal" onClick={() => setInspected(null)} className="btn btn-ghost btn-icon" aria-label="Close">
                <X size={18} strokeWidth={1.5} />
              </button>
            </div>

            {inspected.error_message && (
              <div className="notice notice-error" style={{ marginBottom: '20px' }}>
                <AlertCircle size={16} strokeWidth={1.5} />
                <span>{inspected.error_message}</span>
              </div>
            )}

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '16px' }}>
              <div className="field">
                <span className="field-label">Request</span>
                <pre className="code-block">{JSON.stringify(inspected.request_sent_sanitized || {}, null, 2)}</pre>
              </div>
              <div className="field">
                <span className="field-label">
                  Response · <span className="mono">{inspected.response_status_code ?? 'none'}</span> ·{' '}
                  <span className="mono">{formatMs(inspected.response_time_ms)}</span>
                </span>
                <pre className="code-block">
                  {JSON.stringify(
                    { headers: inspected.response_headers_sanitized, body: inspected.response_body_sanitized },
                    null,
                    2
                  )}
                </pre>
              </div>
            </div>

            <div className="field" style={{ marginTop: '20px' }}>
              <span className="field-label">Checks</span>
              {inspected.assertion_evidence?.length ? (
                <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  {inspected.assertion_evidence.map((ev, i) => {
                    const failed = /failed|not match/i.test(ev);
                    return (
                      <li key={i} style={{ display: 'flex', gap: '8px', alignItems: 'flex-start', fontSize: '13px' }}>
                        {failed ? (
                          <X size={14} strokeWidth={2} color="var(--negative-ink)" style={{ marginTop: '3px', flexShrink: 0 }} />
                        ) : (
                          <Check size={14} strokeWidth={2} color="var(--positive)" style={{ marginTop: '3px', flexShrink: 0 }} />
                        )}
                        <span className="mono" style={{ fontSize: '12px', color: failed ? 'var(--text-primary)' : 'var(--text-secondary)' }}>
                          {ev}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <span className="muted" style={{ fontSize: '13px' }}>
                  No checks recorded
                </span>
              )}
            </div>

            <div className="modal-foot">
              <button className="btn btn-secondary" onClick={() => setInspected(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
