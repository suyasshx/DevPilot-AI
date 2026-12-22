import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { CoverageRule, EndpointCoverage } from '../types/api';

const GROUPS: { id: CoverageRule['group']; label: string }[] = [
  { id: 'status', label: 'Status codes' },
  { id: 'response', label: 'Response bodies' },
  { id: 'auth', label: 'Credentials' },
  { id: 'input', label: 'Invalid input' },
  { id: 'limit', label: 'Values at their limits' },
  { id: 'consistency', label: 'Read-back checks' },
];
const STATE_LABEL = { tested: 'Holds', broken: 'Broken', untested: 'Not tested' };
const STATE_TONE = { tested: 'pass', broken: 'fail', untested: '' };

/** Rules split into the bar's three parts: holds, broken, not tested. */
export const CoverageBar: React.FC<{ tested: number; broken: number; total: number }> = ({ tested, broken, total }) => {
  const part = (n: number) => `${total ? (n / total) * 100 : 0}%`;
  return (
    <span className="coverage-bar" aria-hidden="true">
      <span style={{ width: part(tested - broken), background: 'var(--positive)' }} />
      <span style={{ width: part(broken), background: 'var(--negative)' }} />
    </span>
  );
};

/** Endpoints with broken rules first: that is what someone opens this for. */
export const inReadingOrder = (endpoints: EndpointCoverage[]) => [...endpoints].sort((a, b) => Number(b.broken > 0) - Number(a.broken > 0));

export const CoverageView: React.FC<{ endpoints: EndpointCoverage[] }> = ({ endpoints }) => {
  const ordered = inReadingOrder(endpoints);
  const [open, setOpen] = useState<string | null>(ordered.length ? `${ordered[0].method} ${ordered[0].path}` : null);

  return (
    <ul className="coverage" aria-label="Contract rules by endpoint">
      {ordered.map((e, i) => {
        const key = `${e.method} ${e.path}`;
        const expanded = open === key;
        return (
          <li key={key}>
            <button
              type="button"
              className="coverage-row"
              aria-expanded={expanded}
              aria-controls={`coverage-${i}`}
              onClick={() => setOpen(expanded ? null : key)}
            >
              {expanded ? <ChevronDown size={16} strokeWidth={1.5} /> : <ChevronRight size={16} strokeWidth={1.5} />}
              <span className="coverage-name">
                <span className="method">{e.method}</span>
                <span className="path">{e.path}</span>
              </span>
              <CoverageBar {...e} />
              <span className="num coverage-count">
                {e.tested} of {e.total} tested{e.broken > 0 && <b>, {e.broken} broken</b>}
              </span>
            </button>
            {expanded && (
              <div id={`coverage-${i}`} className="coverage-rules">
                {GROUPS.map((g) => {
                  const rules = e.rules.filter((r) => r.group === g.id);
                  if (!rules.length) return null;
                  return (
                    <section key={g.id} aria-label={g.label}>
                      <h3>{g.label}</h3>
                      <ul>
                        {rules.map((r) => (
                          <li key={r.id} className={r.state}>
                            <span className={`status ${STATE_TONE[r.state]}`}>
                              <span className="sr-only">{STATE_LABEL[r.state]}: </span>
                              {r.label}
                            </span>
                            {r.state === 'broken' && <span className="rule-note bad">Broken</span>}
                            {r.reason && <span className="rule-note">Not tested: {r.reason}</span>}
                          </li>
                        ))}
                      </ul>
                    </section>
                  );
                })}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
};
