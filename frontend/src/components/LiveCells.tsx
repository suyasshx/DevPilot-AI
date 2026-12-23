import React from 'react';
import { LiveResult } from '../lib/useRunStream';

const TONE = { passed: 'pass', failed: 'fail', error: 'warn' };

/** One cell per finished test, appearing as results come in. */
export const LiveCells: React.FC<{ results: LiveResult[] }> = ({ results }) => {
  if (!results.length) return null;
  const failed = results.filter((r) => r.status !== 'passed').length;
  return (
    <div className="live-cells">
      <div className="cells" aria-hidden="true">
        {results.map((r, i) => (
          <span key={i} className={`cell ${TONE[r.status]}`} />
        ))}
      </div>
      <p className="muted num">
        {results.length} test{results.length === 1 ? '' : 's'} finished, {failed} failing
      </p>
    </div>
  );
};
