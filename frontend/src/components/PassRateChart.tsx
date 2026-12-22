import React from 'react';
import { Link } from 'react-router';
import { TestRun } from '../types/api';
import { runLabel } from './ui';

const time = (r: TestRun) => new Date(r.started_at || r.created_at || 0).getTime();

/**
 * Pass rate of each run, oldest to newest. The newest run carries the accent; the rest stay
 * neutral. Bars are links, so the chart is also the fastest way into a run.
 */
export const PassRateChart: React.FC<{ runs: TestRun[]; hrefFor: (r: TestRun) => string; limit?: number }> = ({
  runs,
  hrefFor,
  limit = 12,
}) => {
  const series = runs.filter((r) => r.status === 'completed').sort((a, b) => time(a) - time(b)).slice(-limit);
  if (series.length === 0) return <div className="empty">Run the agent to see pass rates here</div>;
  const latest = series[series.length - 1];

  return (
    <figure className="chart" aria-label={`Pass rate of the last ${series.length} runs`}>
      <div className="chart-plot">
        <div className="chart-grid" aria-hidden="true">
          {[100, 50, 0].map((v) => (
            <span key={v} style={{ bottom: `${v}%` }}>
              <em>{v}%</em>
            </span>
          ))}
        </div>
        <ol className="chart-bars">
          {series.map((r) => {
            const failing = r.failed_tests + r.error_tests;
            const label = `${runLabel(r)}: ${r.pass_rate_pct}% passed, ${r.passed_tests} of ${r.total_tests} tests, ${failing} failing`;
            return (
              <li key={r.id}>
                <Link to={hrefFor(r)} className={`chart-bar${r === latest ? ' latest' : ''}`} aria-label={label}>
                  <span className="bar-fill" style={{ height: `${Math.max(r.pass_rate_pct, 2)}%` }} />
                  <span className="bar-tip" role="presentation">
                    <b className="mono">{runLabel(r)}</b>
                    <span>
                      {r.pass_rate_pct}% · {r.passed_tests}/{r.total_tests} passed
                    </span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ol>
      </div>
      <figcaption className="chart-caption">
        <span>Oldest</span>
        <span>
          Latest <b className="mono">{runLabel(latest)}</b> · {latest.pass_rate_pct}%
        </span>
      </figcaption>
    </figure>
  );
};
