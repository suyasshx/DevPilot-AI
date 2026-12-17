import React from 'react';
import { Link } from 'react-router';
import { Play, ArrowRight } from 'lucide-react';
import { useWorkspace } from '../state/workspace';
import { RunCells } from '../components/ui';
import { PassRateChart } from '../components/PassRateChart';
import { PageSkeleton } from '../components/Skeleton';
import { paths } from '../lib/paths';

const STEPS = [
  {
    to: paths.endpoints,
    title: 'Upload the API contract',
    text: 'An OpenAPI or Swagger file. Every route, parameter, request body and documented response is read from it.',
  },
  {
    to: paths.knowledge,
    title: 'Add test rules and bug history',
    text: 'Markdown notes, QA guidelines and past bug reports. The agent retrieves the relevant passages for each endpoint.',
  },
  {
    to: (slug: string) => paths.runAgent(slug),
    title: 'Run the agent on an endpoint',
    text: 'It writes tests, checks them against the contract, runs them and labels every failure.',
  },
];

export default function OverviewPage() {
  const { project, specs, endpoints, documents, runs, loading } = useWorkspace();
  if (!project || loading) return <PageSkeleton />;
  const slug = project.slug;

  const completed = runs.filter((r) => r.status === 'completed');
  const avgPassRate = completed.length ? Math.round(completed.reduce((a, r) => a + (r.pass_rate_pct || 0), 0) / completed.length) : null;
  const failing = completed.reduce((a, r) => a + r.failed_tests + r.error_tests, 0);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="eyebrow mono">{project.slug}</div>
          <h1 tabIndex={-1}>{project.name}</h1>
          <p className="lead">
            {project.description ||
              'Upload an OpenAPI contract, add your test rules, and let the agent test each endpoint against what the contract promises.'}
          </p>
        </div>
        <Link id="btn-overview-launch" to={paths.runAgent(slug)} className="btn btn-primary">
          <Play size={16} strokeWidth={1.5} />
          Run agent
        </Link>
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
            {failing} failing test{failing === 1 ? '' : 's'} found
          </div>
        </div>
        <div className="stat">
          <div className="stat-label">Average pass rate</div>
          <div className="stat-value">
            {avgPassRate === null ? '–' : avgPassRate}
            {avgPassRate !== null && <small>%</small>}
          </div>
          <div className="stat-meta">
            Across {completed.length} completed run{completed.length === 1 ? '' : 's'}
          </div>
        </div>
      </div>

      <div className="grid-main">
        <section className="card" aria-labelledby="chart-title">
          <div className="card-header">
            <div>
              <h2 id="chart-title" className="card-title">
                Pass rate by run
              </h2>
              <p className="card-subtitle">Each bar is a run; open one to see which tests failed and why</p>
            </div>
            {runs.length > 0 && (
              <Link to={paths.runs(slug)} className="btn btn-ghost btn-sm">
                All runs
                <ArrowRight size={14} strokeWidth={1.5} />
              </Link>
            )}
          </div>
          <PassRateChart runs={runs} hrefFor={(r) => paths.run(slug, r.run_uuid)} />
        </section>

        <section className="card" aria-labelledby="how-title">
          <h2 id="how-title" className="card-title" style={{ marginBottom: '16px' }}>
            How it works
          </h2>
          <ol className="how">
            {STEPS.map((s, i) => (
              <li key={s.title}>
                <span className="mono muted">0{i + 1}</span>
                <div>
                  <Link to={s.to(slug)}>{s.title}</Link>
                  <p className="secondary">{s.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      </div>

      <section className="card card-flush" aria-labelledby="recent-title">
        <div className="card-header" style={{ padding: '16px 20px 0', marginBottom: '8px' }}>
          <h2 id="recent-title" className="card-title">
            Recent runs
          </h2>
        </div>
        {runs.length === 0 ? (
          <div className="empty">No runs yet. Run the agent on an endpoint and its results appear here</div>
        ) : (
          <ul className="list">
            {runs.slice(0, 5).map((r) => (
              <li key={r.id}>
                <Link to={paths.run(slug, r.run_uuid)} className="list-row clickable">
                  <span style={{ flex: 1, minWidth: 0 }}>
                    <span className="mono" style={{ fontSize: '13px', color: 'var(--text-primary)' }}>
                      {r.run_uuid}
                    </span>
                    <span className="muted" style={{ display: 'block', fontSize: '12px', marginTop: '4px' }}>
                      {r.total_tests} tests · {r.passed_tests} passed · {r.failed_tests + r.error_tests} failing
                      {r.status !== 'completed' ? ` · ${r.status}` : ''}
                    </span>
                  </span>
                  <RunCells run={r} />
                  <span className="num" style={{ width: '48px', textAlign: 'right', fontSize: '15px', color: 'var(--text-primary)' }}>
                    {r.pass_rate_pct}%
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
