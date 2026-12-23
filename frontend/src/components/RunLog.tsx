import React, { useEffect, useRef } from 'react';
import { splitLog } from '../lib/useRunStream';

/** The agent's log. Follows new lines unless the reader has scrolled up. */
export const RunLog: React.FC<{ lines: string[]; empty: string }> = ({ lines, empty }) => {
  const box = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  useEffect(() => {
    if (box.current && following.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines]);

  return (
    <section className="terminal" aria-label="Agent log">
      <div className="terminal-head">
        <span>Agent log</span>
        <span className="mono muted" style={{ fontSize: '12px' }}>
          {lines.length} lines
        </span>
      </div>
      <div
        id="terminal-log-output"
        className="terminal-body"
        ref={box}
        tabIndex={0}
        role="log"
        aria-label="Agent log lines"
        aria-live="off"
        onScroll={(e) => {
          const el = e.currentTarget;
          following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
        }}
      >
        {lines.length === 0 ? (
          <div className="muted">{empty}</div>
        ) : (
          lines.map((line, i) => {
            const { tag, msg } = splitLog(line);
            const kind = tag === 'error' ? 'error' : tag === 'endpoint' ? 'stage' : '';
            return (
              <div key={i} className={`log-line ${kind}`}>
                <span className="log-tag">{tag}</span>
                <span className="log-msg">{msg}</span>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
};
