import React, { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { Info, X } from 'lucide-react';
import { LIVE_DEMO_URL, REPLAY, replayRecordedAt } from '../services/replay';
import { paths } from '../lib/paths';

const DISMISS_KEY = 'devpilot.demoBannerDismissed';

const wasDismissed = () => {
  try {
    return sessionStorage.getItem(DISMISS_KEY) === '1';
  } catch {
    return false;
  }
};

/** Short guide shown to visitors of the public demo. Stays dismissed for the visit. */
export const DemoBanner: React.FC<{ slug: string }> = ({ slug }) => {
  const [hidden, setHidden] = useState(wasDismissed);
  const [recordedAt, setRecordedAt] = useState<string | null>(null);
  useEffect(() => {
    if (REPLAY) replayRecordedAt().then(setRecordedAt);
  }, []);
  if (hidden) return null;

  const dismiss = () => {
    setHidden(true);
    try {
      sessionStorage.setItem(DISMISS_KEY, '1');
    } catch {
      /* fine: it just reappears next visit */
    }
  };

  return (
    <div id="demo-banner" role="note" className="notice" style={{ marginBottom: '24px' }}>
      <Info size={16} strokeWidth={1.5} />
      <div style={{ flex: 1 }}>
        <div style={{ color: 'var(--text-primary)', fontWeight: 500 }}>
          {REPLAY ? 'Recorded demo' : 'Live demo'}: the sample e-commerce API has 4 planted bugs
        </div>
        <div style={{ marginTop: '4px' }}>
          Start with <Link to={paths.runs(slug)}>Runs</Link> to see what the agent found. In{' '}
          <Link to={paths.runWholeApi(slug)}>Run agent</Link>, {REPLAY ? 'replay a test of' : 'test'} the whole API and watch it live.{' '}
          <Link to={paths.knowledge(slug)}>Knowledge</Link> holds the test rules and past bug reports the agent retrieves before
          writing tests.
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
          {' '}Press <kbd>?</kbd> for keyboard shortcuts.
        </div>
      </div>
      <button type="button" aria-label="Dismiss" onClick={dismiss} className="btn btn-ghost btn-icon btn-sm">
        <X size={16} strokeWidth={1.5} />
      </button>
    </div>
  );
};
