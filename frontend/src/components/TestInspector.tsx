import React, { useId, useMemo, useRef } from 'react';
import { ChevronUp, ChevronDown, X, Copy, Terminal } from 'lucide-react';
import { TestResult } from '../types/api';
import { Dialog } from './Overlay';
import { JsonView } from './JsonView';
import { ResultStatus, StatusCodes, formatMs } from './ui';
import { expectedStatus, violations } from '../lib/evidence';
import { buildCurl, StoredRequest } from '../lib/curl';
import { useToast } from '../lib/toast';
import { useHotkeys } from '../lib/hotkeys';

interface Props {
  result: TestResult;
  position: number;
  total: number;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}

/** Who wrote a test: the coverage step, the offline generator, or a language model. */
export function writtenBy(source: string | null | undefined): string {
  if (!source || source === 'unknown') return '';
  if (source === 'contract-coverage') return 'Added to check a contract rule nothing else tested';
  if (source === 'offline-contract-generator') return 'Written from the contract by the offline generator';
  return `Written by ${source}`;
}

/** One plain sentence on what happened, built only from the recorded evidence. */
export function explain(r: TestResult): string {
  const actual = r.response_status_code;
  const expected = expectedStatus(r);
  if (actual == null) return 'The API never answered, so nothing could be checked.';
  if (r.status === 'passed' && expected !== actual) return `The API answered ${actual}, which the contract also allows here.`;
  if (expected != null && expected < 300 && (actual === 422 || actual === 400))
    return `The contract says this request is valid. The API refused it with ${actual}.`;
  if (expected != null && expected !== actual)
    return `${r.requires_review ? 'The expected answer is' : 'The contract expects'} ${expected}${r.requires_review ? '' : ' for this request'}. The API answered ${actual}.`;
  if (violations(r).length > 0 || (r.status !== 'passed' && r.assertion_evidence.some((l) => /schema check failed/i.test(l))))
    return `The status code was right (${actual}), but the response body breaks the documented schema.`;
  if (r.status === 'passed') return `The API answered ${actual}, as the contract says it should.`;
  return r.error_message || 'The test did not pass.';
}

async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export const TestInspector: React.FC<Props> = ({ result: r, position, total, onPrev, onNext, onClose }) => {
  const titleId = useId();
  const notify = useToast();
  const request = (r.request_sent_sanitized || {}) as StoredRequest;
  const marks = useMemo(() => violations(r), [r]);
  const headers = r.response_headers_sanitized || {};
  const headerCount = Object.keys(headers).length;

  useHotkeys({ j: onNext, k: onPrev });
  const heading = useRef<HTMLHeadingElement>(null);

  const copyText = async (text: string, what: string) => {
    const ok = await copy(text);
    notify(ok ? `${what} copied` : 'Copying is blocked in this browser', ok ? 'success' : 'error');
  };

  return (
    <Dialog labelledBy={titleId} onClose={onClose} placement="right" className="drawer" initialFocus={heading}>
      <header className="drawer-head">
        <div className="drawer-meta">
          <span className="mono muted">{r.path ? `${r.method} ${r.path}` : r.test_id_code}</span>
          <ResultStatus result={r} />
          <StatusCodes result={r} />
        </div>
        <div className="drawer-tools">
          <span className="muted num" aria-live="polite">
            {position + 1} of {total}
          </span>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onPrev} disabled={position <= 0} aria-label="Previous test (K)" title="Previous (K)">
            <ChevronUp size={16} strokeWidth={1.5} />
          </button>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onNext} disabled={position >= total - 1} aria-label="Next test (J)" title="Next (J)">
            <ChevronDown size={16} strokeWidth={1.5} />
          </button>
          <button type="button" id="btn-close-inspect-modal" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close (Esc)">
            <X size={18} strokeWidth={1.5} />
          </button>
        </div>
        <h2 id={titleId} ref={heading} tabIndex={-1}>
          {r.test_name}
        </h2>
        <p className={`verdict-line ${r.status === 'passed' ? '' : 'bad'}`}>{explain(r)}</p>
        {marks.length > 0 && (
          <ul className="violations">
            {marks.slice(0, 4).map((m, i) => (
              <li key={i}>
                <code>{['body', ...m.path].map((p) => (typeof p === 'number' ? `[${p}]` : p)).join('.').replace(/\.\[/g, '[')}</code>{' '}
                <span>{m.message}</span>
              </li>
            ))}
            {marks.length > 4 && <li className="muted">and {marks.length - 4} more</li>}
          </ul>
        )}
      </header>

      <div className="drawer-body">
        <section aria-labelledby={`${titleId}-req`}>
          <div className="pane-head">
            <h3 id={`${titleId}-req`}>Request</h3>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => copyText(buildCurl(request), 'cURL command')}>
              <Terminal size={14} strokeWidth={1.5} />
              Copy as cURL
            </button>
          </div>
          <p className="request-line mono">
            <b>{(request.method || 'GET').toUpperCase()}</b> {request.url}
          </p>
          {request.body !== undefined && request.body !== null && JSON.stringify(request.body) !== '{}' && (
            <JsonView value={request.body} label="Request body" />
          )}
          {Object.keys(request.query_params || {}).length > 0 && (
            <JsonView value={request.query_params} label="Query parameters" />
          )}
        </section>

        <section aria-labelledby={`${titleId}-res`}>
          <div className="pane-head">
            <h3 id={`${titleId}-res`}>
              Response <span className="mono muted">· {r.response_status_code ?? 'none'} · {formatMs(r.response_time_ms)}</span>
            </h3>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => copyText(JSON.stringify(r.response_body_sanitized, null, 2), 'Response body')}
            >
              <Copy size={14} strokeWidth={1.5} />
              Copy body
            </button>
          </div>
          <JsonView value={r.response_body_sanitized ?? null} marks={marks} label="Response body" />
          {headerCount > 0 && (
            <details className="headers">
              <summary>Headers ({headerCount})</summary>
              <dl>
                {Object.entries(headers).map(([k, v]) => (
                  <div key={k}>
                    <dt className="mono">{k}</dt>
                    <dd className="mono">{v}</dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
        </section>

        <section aria-labelledby={`${titleId}-checks`}>
          <h3 id={`${titleId}-checks`}>Checks</h3>
          {(r.description || writtenBy(r.source)) && (
            <p className="secondary test-about">
              {r.description} {writtenBy(r.source) && <span className="muted">{writtenBy(r.source)}.</span>}
              {r.requires_review && <span className="muted"> The contract doesn&apos;t state this outright, so a person should confirm it.</span>}
            </p>
          )}
          {r.assertion_evidence?.length ? (
            <ul className="checks">
              {r.assertion_evidence.map((ev, i) => (
                <li key={i} className={/failed|not match/i.test(ev) ? 'failed' : ''}>
                  {ev}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No checks recorded</p>
          )}
        </section>
      </div>
    </Dialog>
  );
};
