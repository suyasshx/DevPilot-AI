import React from 'react';
import { Play, ArrowRight } from 'lucide-react';
import { Project, ApiSpecification, ApiEndpoint, KnowledgeDocument, TestRun } from '../types/api';
import { RunCells } from './ui';

interface OverviewViewProps {
  project: Project;
  specs: ApiSpecification[];
  endpoints: ApiEndpoint[];
  documents: KnowledgeDocument[];
  runs: TestRun[];
  onNavigate: (tab: string) => void;
}

const STEPS = [
  {
    tab: 'specs',
    title: 'Upload the API contract',
    text: 'An OpenAPI or Swagger file. Every route, parameter, request body and documented response is read from it.',
  },
  {
    tab: 'knowledge',
    title: 'Add test rules and bug history',
    text: 'Markdown notes, QA guidelines and past bug reports. The agent retrieves the relevant passages for each endpoint.',
  },
  {
    tab: 'workflow',
    title: 'Run the agent on an endpoint',
    text: 'It writes tests, checks them against the contract, runs them and labels every failure.',
  },
];

export const OverviewView: React.FC<OverviewViewProps> = ({ project, specs, endpoints, documents, runs, onNavigate }) => {
  const completedRuns = runs.filter((r) => r.status === 'completed');
  const avgPassRate =
    completedRuns.length > 0
      ? Math.round(completedRuns.reduce((acc, r) => acc + (r.pass_rate_pct || 0), 0) / completedRuns.length)
      : null;
  const totalFailures = completedRuns.reduce((acc, r) => acc + r.failed_tests + r.error_tests, 0);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="eyebrow mono">{project.slug}</div>
          <h1>{project.name}</h1>
          <p className="lead">
            {project.description ||
              'Upload an OpenAPI contract, add your test rules, and let the agent test each endpoint against what the contract promises.'}
          </p>
        </div>
        <button id="btn-overview-launch" onClick={() => onNavigate('workflow')} className="btn btn-primary">
          <Play size={16} strokeWidth={1.5} />
          Run agent
        </button>
      </header>

      <div className="grid-stats">
        <div className="stat">
          <div className="stat-label">Endpoints</div>
          <div className="stat-value">{endpoints.length}</div>
          <div className="stat-meta">
            From {specs.length} contract{specs.length === 1 ? '' : 's'}
          </div>
        </div>
        <div className="stat">
          <div className="stat-label">Knowledge documents</div>
          <div className="stat-value">{documents.length}</div>
          <div className="stat-meta">Rules and bug reports</div>
        </div>
        <div className="stat">
          <div className="stat-label">Runs</div>
          <div className="stat-value">{runs.length}</div>
          <div className="stat-meta">
            {totalFailures} failing test{totalFailures === 1 ? '' : 's'} found
          </div>
        </div>
        <div className="stat">
          <div className="stat-label">Average pass rate</div>
          <div className="stat-value">
            {avgPassRate === null ? '–' : avgPassRate}
            {avgPassRate !== null && <small>%</small>}
          </div>
          <div className="stat-meta">
            Across {completedRuns.length} completed run{completedRuns.length === 1 ? '' : 's'}
          </div>
        </div>
      </div>

      <div className="grid-main">
        <section className="card card-flush">
          <div className="card-header" style={{ padding: '16px 20px 0', marginBottom: '8px' }}>
            <h2 className="card-title">Recent runs</h2>
            {runs.length > 0 && (
              <button onClick={() => onNavigate('runs')} className="btn btn-ghost btn-sm">
                All runs
                <ArrowRight size={14} strokeWidth={1.5} />
              </button>
            )}
          </div>
          {runs.length === 0 ? (
            <div className="empty">No runs yet. Run the agent on an endpoint and its results appear here</div>
          ) : (
            <div className="list">
              {runs.slice(0, 5).map((r) => (
                <div key={r.id} className="list-row clickable" onClick={() => onNavigate('runs')}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                      <span className="mono" style={{ fontSize: '13px' }}>
                        {r.run_uuid}
                      </span>
                      {r.status !== 'completed' && <span className="status fail">{r.status}</span>}
                    </div>
                    <div className="muted" style={{ fontSize: '12px', marginTop: '4px' }}>
                      {r.total_tests} tests · {r.passed_tests} passed · {r.failed_tests + r.error_tests} failing
                    </div>
                  </div>
                  <RunCells run={r} />
                  <div className="num" style={{ width: '48px', textAlign: 'right', fontSize: '15px' }}>
                    {r.pass_rate_pct}%
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card">
          <h2 className="card-title" style={{ marginBottom: '16px' }}>
            How it works
          </h2>
          <ol style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {STEPS.map((s, i) => (
              <li key={s.tab} style={{ display: 'grid', gridTemplateColumns: '20px 1fr', gap: '12px' }}>
                <span className="mono muted" style={{ fontSize: '12px', lineHeight: '20px' }}>
                  0{i + 1}
                </span>
                <div>
                  <button type="button" className="link-button" style={{ fontWeight: 500 }} onClick={() => onNavigate(s.tab)}>
                    {s.title}
                  </button>
                  <p className="secondary" style={{ fontSize: '13px', marginTop: '4px' }}>
                    {s.text}
                  </p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  );
};
