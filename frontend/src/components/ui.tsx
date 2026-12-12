import React from 'react';
import { TestResult, TestRun } from '../types/api';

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
  invalid_test: '#6b6b70',
  generation_error: '#55555a',
  infrastructure_failure: '#45454a',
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

/** The expected status code, read from the executor's check evidence ("... (expected 404)"). */
export function expectedStatus(r: TestResult): number | null {
  for (const line of r.assertion_evidence || []) {
    const m = line.match(/\(expected (\d{3})\)/);
    if (m) return Number(m[1]);
  }
  return null;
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
      {cells.slice(0, 40).map((tone, i) => (
        <span key={i} className={`cell ${tone === 'neutral' ? '' : tone}`} />
      ))}
    </span>
  );
};

export function formatMs(ms: number | undefined | null): string {
  return `${(ms ?? 0).toFixed(1)} ms`;
}

export function shortId(id: string): string {
  return id.replace(/^run-/, '').slice(0, 8);
}
