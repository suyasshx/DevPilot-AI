import React, { useState } from 'react';
import { Sparkles, X } from 'lucide-react';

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
          Live demo: the target e-commerce API has 4 planted bugs. Can the agent find them?
        </div>
        <ol style={{ margin: 0, paddingLeft: '18px' }}>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('runs')}>Execution Runs</button>
            {' '}shows runs the agent already did: open one, inspect failures, or view the HTML report.
          </li>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('workflow')}>Autonomous QA Agent</button>
            {' '}lets you run it yourself: pick <code>POST /orders</code> and press Launch.
          </li>
          <li>
            <button type="button" style={stepStyle} onClick={() => onNavigate('knowledge')}>Knowledge &amp; Docs</button>
            {' '}holds the QA rules and past bug reports the agent uses as grounding (RAG).
          </li>
        </ol>
        <div style={{ marginTop: '6px', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
          This workspace is private to you and is deleted automatically after 24 hours.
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
