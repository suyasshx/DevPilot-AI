import React, { useEffect, useState } from 'react';
import { Info, X } from 'lucide-react';
import { LIVE_DEMO_URL, REPLAY, replayRecordedAt } from '../services/replay';

interface DemoBannerProps {
  onNavigate: (tab: string) => void;
}

/** Short guide shown to visitors of the public demo. */
export const DemoBanner: React.FC<DemoBannerProps> = ({ onNavigate }) => {
  const [hidden, setHidden] = useState(false);
  const [recordedAt, setRecordedAt] = useState<string | null>(null);
  useEffect(() => {
    if (REPLAY) replayRecordedAt().then(setRecordedAt);
  }, []);
  if (hidden) return null;

  const go = (tab: string, label: string) => (
    <button type="button" className="link-button" onClick={() => onNavigate(tab)}>
      {label}
    </button>
  );

  return (
    <div id="demo-banner" role="note" className="notice" style={{ marginBottom: '24px' }}>
      <Info size={16} strokeWidth={1.5} />
      <div style={{ flex: 1 }}>
        <div style={{ color: 'var(--text-primary)', fontWeight: 500 }}>
          {REPLAY ? 'Recorded demo' : 'Live demo'}: the sample e-commerce API has 4 planted bugs
        </div>
        <div style={{ marginTop: '4px' }}>
          Start with {go('runs', 'Runs')} to see what the agent found. In {go('workflow', 'Run agent')}, pick{' '}
          <code>POST /orders</code> to {REPLAY ? 'replay' : 'start'} a run. {go('knowledge', 'Knowledge')} holds the
          test rules and past bug reports the agent retrieves before writing tests.
        </div>
        <div className="muted" style={{ marginTop: '4px', fontSize: '12px' }}>
          {REPLAY ? (
            <>
              Recorded from the real system
              {recordedAt ? ` on ${new Date(recordedAt).toLocaleDateString(undefined, { dateStyle: 'medium' })}` : ''}.
              {LIVE_DEMO_URL && (
                <>
                  {' '}
                  <a href={LIVE_DEMO_URL}>Open the live demo</a> to run it yourself.
                </>
              )}
            </>
          ) : (
            'This workspace is private to you and is deleted after 24 hours.'
          )}
        </div>
      </div>
      <button type="button" aria-label="Dismiss" onClick={() => setHidden(true)} className="btn btn-ghost btn-icon btn-sm">
        <X size={16} strokeWidth={1.5} />
      </button>
    </div>
  );
};
