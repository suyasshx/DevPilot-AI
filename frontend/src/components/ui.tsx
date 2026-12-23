import React from 'react';
import { TestResult, TestRun } from '../types/api';
import { expectedStatus } from '../lib/evidence';

export { expectedStatus };

/** Human labels for the failure taxonomy. */
export const TAXONOMY_LABELS: Record<string, string> = {
  none: 'Passed',
  contract_violation: 'Contract violation',
  execution_error: 'Execution error',
  invalid_test: 'Invalid test',
  generation_error: 'Generation error',
  infrastructure_failure: 'Infrastructure failure',
};

/** Only real outcomes get a hue: pass, a broken contract, a crash. The rest stay neutral. */
export const TAXONOMY_COLORS: Record<string, string> = {
  none: 'var(--positive)',
  contract_violation: 'var(--negative)',
  execution_error: 'var(--caution)',
  invalid_test: 'var(--tax-neutral-1)',
  generation_error: 'var(--tax-neutral-2)',
  infrastructure_failure: 'var(--tax-neutral-3)',
};

export type Tone = 'pass' | 'fail' | 'warn' | 'neutral';

export function resultTone(r: Pick<TestResult, 'status' | 'failure_category'>): Tone {
  if (r.status === 'passed') return 'pass';
  if (r.failure_category === 'execution_error' || r.status === 'error') return 'warn';
  if (r.status === 'failed') return 'fail';
  return 'neutral';
}

export function resultLabel(r: Pick<TestResult, 'status' | 'failure_category'>): string {
  if (r.status === 'passed') return 'Passed';
  if (r.status === 'skipped') return 'Skipped';
  return TAXONOMY_LABELS[r.failure_category] || (r.status === 'error' ? 'Error' : 'Failed');
}

/** Signature detail: the status code the contract expects and the one the API returned. */
export const StatusCodes: React.FC<{ result: TestResult }> = ({ result }) => {
  const actual = result.response_status_code;
  if (actual == null) return <span className="codes"><span className="expected">no response</span></span>;
  const expected = expectedStatus(result);
  const mismatch = expected != null && expected !== actual;
  const schemaFailed =
    !mismatch && result.status !== 'passed' && (result.assertion_evidence || []).some((l) => /schema check failed/i.test(l));
  return (
    <span className={`codes${mismatch ? ' mismatch' : ''}`} title={expected != null ? `Expected ${expected}, got ${actual}` : undefined}>
      {mismatch && (
        <>
          <span className="expected">{expected}</span>
          <span className="arrow">→</span>
        </>
      )}
      <span className="actual">{actual}</span>
      {schemaFailed && <span className="note">schema</span>}
    </span>
  );
};

export const ResultStatus: React.FC<{ result: Pick<TestResult, 'status' | 'failure_category'> }> = ({ result }) => (
  <span className={`status ${resultTone(result)}`}>{resultLabel(result)}</span>
);

/** One cell per test in a run, from its pass, fail and error counts. */
export const RunCells: React.FC<{ run: Pick<TestRun, 'passed_tests' | 'failed_tests' | 'error_tests' | 'total_tests'> }> = ({ run }) => {
  const other = Math.max(0, run.total_tests - run.passed_tests - run.failed_tests - run.error_tests);
  const cells: Tone[] = [
    ...Array(run.passed_tests).fill('pass'),
    ...Array(run.failed_tests).fill('fail'),
    ...Array(run.error_tests).fill('warn'),
    ...Array(other).fill('neutral'),
  ];
  return (
    <span className="cells" aria-label={`${run.passed_tests} passed, ${run.failed_tests} failed, ${run.error_tests} errors`}>
      {sampleCells(cells, 30).map((tone, i) => (
        <span key={i} className={`cell ${tone === 'neutral' ? '' : tone}`} />
      ))}
    </span>
  );
};

/** At most `max` cells, keeping every kind of outcome visible: one failure in 200 tests still shows. */
export function sampleCells(cells: Tone[], max: number): Tone[] {
  if (cells.length <= max) return cells;
  const order: Tone[] = ['pass', 'fail', 'warn', 'neutral'];
  const share = order.map((t) => cells.filter((c) => c === t).length).map((n) => (n ? Math.max(1, Math.floor((n / cells.length) * max)) : 0));
  share[share.indexOf(Math.max(...share))] += max - share.reduce((a, b) => a + b, 0);
  return order.flatMap((t, i) => Array<Tone>(share[i]).fill(t));
}

/** What a run tested: "POST /orders", "10 endpoints", or its ID for older runs. */
export const runLabel = (r: Pick<TestRun, 'run_uuid' | 'summary_metrics'>) => r.summary_metrics?.scope?.label || r.run_uuid;

export function formatMs(ms: number | undefined | null): string {
  return `${(ms ?? 0).toFixed(1)} ms`;
}
