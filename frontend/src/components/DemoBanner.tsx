import React, { useEffect, useState } from 'react';
import { Sparkles, X } from 'lucide-react';
import { LIVE_DEMO_URL, REPLAY, replayRecordedAt } from '../services/replay';

interface DemoBannerProps {
  onNavigate: (tab: string) => void;
}

const stepStyle: React.CSSProperties = {
  background: 'none',
  border: 'none',
  padding: 0,
  color: 'var(--accent-cyan)',
  fontWeight: 600,
  cursor: 'pointer',
  fontSize: 'inherit',
  textDecoration: 'underline',
  textUnderlineOffset: '3px',
};

/** Short guided tour shown to visitors of the public live demo. */
export const DemoBanner: React.FC<DemoBannerProps> = ({ onNavigate }) => {
  const [hidden, setHidden] = useState(false);
  const [recordedAt, setRecordedAt] = useState<string | null>(null);
  useEffect(() => {
    if (REPLAY) replayRecordedAt().then(setRecordedAt);
  }, []);
  if (hidden) return null;

  return (
    <div
      id="demo-banner"
      role="note"
      className="glass-panel"
      style={{
        display: 'flex',
        gap: '14px',
        alignItems: 'flex-start',
        padding: '14px 18px',
        marginBottom: '20px',
        border: '1px solid rgba(56, 189, 248, 0.35)',
        background: 'rgba(56, 189, 248, 0.07)',
      }}
    >
      <Sparkles size={20} color="var(--accent-cyan)" style={{ flexShrink: 0, marginTop: '2px' }} />
      <div style={{ flex: 1, fontSize: '0.86rem', color: 'var(--text-secondary)', lineHeight: 1.6 }}>
        <div style={{ color: 'var(--text-primary)', fontWeight: 700, marginBottom: '4px' }}>
          {REPLAY
            ? 'Recorded demo: the target e-commerce API has 4 planted bugs. See how the agent found them.'
            : 'Live demo: the target e-commerce API has 4 planted bugs. Can the agent find them?'}
        </div>
        <ol style={{ margin: 0, paddingLeft: '18px' }}>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('runs')}>Execution Runs</button>
            {' '}shows runs the agent already did: open one, inspect failures, or view the HTML report.
          </li>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('workflow')}>Autonomous QA Agent</button>
            {REPLAY
              ? <> replays a real recorded run: pick <code>POST /orders</code> and press Launch.</>
              : <> lets you run it yourself: pick <code>POST /orders</code> and press Launch.</>}
          </li>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('knowledge')}>Knowledge &amp; Docs</button>
            {' '}holds the QA rules and past bug reports the agent uses as grounding (RAG).
          </li>
        </ol>
        <div style={{ marginTop: '6px', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
          {REPLAY ? (
            <>
              Everything here was recorded from the real system
              {recordedAt ? ` on ${new Date(recordedAt).toLocaleDateString(undefined, { dateStyle: 'medium' })}` : ''}.
              {LIVE_DEMO_URL && (
                <>
                  {' '}
                  <a href={LIVE_DEMO_URL} style={{ color: 'var(--accent-cyan)' }}>Open the live demo</a> to run it for real.
                </>
              )}
            </>
          ) : (
            'This workspace is private to you and is deleted automatically after 24 hours.'
          )}
        </div>
      </div>
      <button
        type="button"
        aria-label="Dismiss demo guide"
        onClick={() => setHidden(true)}
        style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: 0 }}
      >
        <X size={18} />
      </button>
    </div>
  );
};
