import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, ListChecks, Loader2, Play } from 'lucide-react';
import { auth, AuthUser, PublicMeta } from '../services/api';
import { LIVE_DEMO_URL } from '../services/replay';

interface AuthViewProps {
  onAuthenticated: (user: AuthUser) => void;
  meta?: PublicMeta | null;
}

type Mode = 'login' | 'register' | 'forgot' | 'reset' | 'verify';

const PASSWORD_HINT = 'At least 10 characters, using 3 of: lowercase, uppercase, digits, symbols';

/** Reads ?token= from /reset-password or /verify-email links, then removes it from the address bar. */
function readLinkFromUrl(): { mode: Mode; token: string | null } {
  const path = window.location.pathname;
  const token = new URLSearchParams(window.location.search).get('token');
  let mode: Mode = 'login';
  if (path === '/reset-password' && token) mode = 'reset';
  if (path === '/verify-email' && token) mode = 'verify';
  if (mode !== 'login') window.history.replaceState(null, '', '/');
  return { mode, token };
}

const TITLES: Record<Mode, string> = {
  login: 'Sign in',
  register: 'Create your account',
  forgot: 'Reset your password',
  reset: 'Choose a new password',
  verify: 'Confirming your email',
};

export const AuthView: React.FC<AuthViewProps> = ({ onAuthenticated, meta }) => {
  const initial = useRef(readLinkFromUrl()).current;
  const [mode, setMode] = useState<Mode>(initial.mode);
  const [linkToken] = useState<string | null>(initial.token);
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [needsVerification, setNeedsVerification] = useState(false);
  const [startingDemo, setStartingDemo] = useState(false);

  // One sign-in at a time: a late answer must not swap the account another one just opened.
  const busy = loading || startingDemo;

  const startDemo = async () => {
    if (busy) return;
    setStartingDemo(true);
    setError(null);
    try {
      onAuthenticated(await auth.startDemo());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The demo could not be started');
      setStartingDemo(false);
    }
  };

  const switchMode = (next: Mode) => {
    setMode(next);
    setError(null);
    setNotice(null);
    setPassword('');
    setNeedsVerification(false);
  };

  // Email confirmation links confirm automatically.
  useEffect(() => {
    if (mode !== 'verify' || !linkToken) return;
    auth
      .confirmEmail(linkToken)
      .then((msg) => {
        setMode('login');
        setNotice(msg);
      })
      .catch((err: Error) => {
        setMode('login');
        setError(err.message);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === 'login') {
        try {
          const user = await auth.login(email.trim(), password);
          setPassword('');
          onAuthenticated(user);
        } catch (err) {
          const message = err instanceof Error ? err.message : '';
          setNeedsVerification(/confirm your email/i.test(message));
          throw err;
        }
      } else if (mode === 'register') {
        const result = await auth.register(email.trim(), username.trim(), password);
        setPassword('');
        if ('user' in result) {
          onAuthenticated(result.user);
        } else {
          switchMode('login');
          setNotice(result.pendingMessage);
        }
      } else if (mode === 'forgot') {
        setNotice(await auth.requestPasswordReset(email.trim()));
      } else if (mode === 'reset' && linkToken) {
        const msg = await auth.confirmPasswordReset(linkToken, password);
        switchMode('login');
        setNotice(msg);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong');
    } finally {
      setLoading(false);
    }
  };

  const resendVerification = async () => {
    setError(null);
    try {
      setNotice(await auth.resendVerification(email.trim()));
      setNeedsVerification(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not resend email');
    }
  };

  const showEmail = mode === 'login' || mode === 'register' || mode === 'forgot';
  const showPassword = mode === 'login' || mode === 'register' || mode === 'reset';
  const isNewPassword = mode === 'register' || mode === 'reset';
  const submitLabel = {
    login: 'Sign in',
    register: 'Create account',
    forgot: 'Send reset link',
    reset: 'Set new password',
    verify: '',
  }[mode];
  const replay = Boolean(meta?.replay);

  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '16px' }}>
      <div style={{ width: '100%', maxWidth: '400px' }}>
        <div className="brand" style={{ marginBottom: '24px' }}>
          <ListChecks size={18} strokeWidth={2} />
          <span>DevPilot AI</span>
        </div>

        <div className="card" style={{ padding: '24px' }}>
          <h1 style={{ fontSize: '22px', lineHeight: '28px', fontWeight: 500 }}>
            {replay ? 'See the agent at work' : TITLES[mode]}
          </h1>
          <p className="secondary" style={{ fontSize: '14px', lineHeight: '22px', marginTop: '8px', marginBottom: '20px' }}>
            {mode === 'login' &&
              (replay || meta?.demo_mode
                ? 'An agent that tests an API against its OpenAPI contract and explains every failure it finds.'
                : 'Use the email and password you registered with.')}
            {mode === 'register' && 'Your projects are private to your account.'}
            {mode === 'forgot' && "Enter your account's email and we'll send you a reset link."}
            {mode === 'reset' && 'This signs you out on every other device.'}
            {mode === 'verify' && 'Confirming your email'}
          </p>

          {error && (
            <div role="alert" className="notice notice-error" style={{ marginBottom: '16px' }}>
              <AlertCircle size={16} strokeWidth={1.5} />
              <div>
                {error}
                {needsVerification && (
                  <div style={{ marginTop: '4px' }}>
                    <button type="button" className="link-button" onClick={resendVerification}>
                      Resend confirmation email
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}

          {notice && (
            <div role="status" className="notice notice-success" style={{ marginBottom: '16px' }}>
              <CheckCircle2 size={16} strokeWidth={1.5} />
              <span>{notice}</span>
            </div>
          )}

          {meta?.demo_mode && mode === 'login' && (
            <div style={{ marginBottom: replay ? 0 : '20px' }}>
              <button
                id="btn-try-demo"
                type="button"
                className="btn btn-primary btn-lg btn-block"
                onClick={startDemo}
                disabled={busy}
              >
                {startingDemo ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Play size={16} strokeWidth={1.5} />}
                {startingDemo ? 'Preparing your workspace' : replay ? 'Open the demo' : 'Try the live demo'}
              </button>
              <p className="muted" style={{ fontSize: '12px', lineHeight: '16px', marginTop: '8px', textAlign: 'center' }}>
                {replay
                  ? 'A recorded session of the real agent testing a sample API with 4 planted bugs'
                  : 'No sign-up. A private workspace with a sample API that has 4 planted bugs'}
              </p>
              {replay && LIVE_DEMO_URL && (
                <p style={{ fontSize: '13px', marginTop: '16px', textAlign: 'center' }}>
                  <a href={LIVE_DEMO_URL}>Run the live version instead</a>
                </p>
              )}
              {!replay && (
                <div className="muted" style={{ display: 'flex', alignItems: 'center', gap: '12px', marginTop: '20px', fontSize: '12px' }}>
                  <span style={{ flex: 1, height: '1px', background: 'var(--border)' }} />
                  or sign in
                  <span style={{ flex: 1, height: '1px', background: 'var(--border)' }} />
                </div>
              )}
            </div>
          )}

          {mode !== 'verify' && !replay && (
            <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
              {showEmail && (
                <div className="field">
                  <label htmlFor="input-auth-email" className="field-label">Email</label>
                  <input
                    id="input-auth-email"
                    type="email"
                    className="input"
                    autoComplete="email"
                    maxLength={254}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    autoFocus
                  />
                </div>
              )}

              {mode === 'register' && (
                <div className="field">
                  <label htmlFor="input-auth-username" className="field-label">Username</label>
                  <input
                    id="input-auth-username"
                    type="text"
                    className="input"
                    autoComplete="username"
                    pattern="[A-Za-z0-9_.\-]{3,50}"
                    title="3-50 characters: letters, digits, dot, dash or underscore"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </div>
              )}

              {showPassword && (
                <div className="field">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                    <label htmlFor="input-auth-password" className="field-label">
                      {mode === 'reset' ? 'New password' : 'Password'}
                    </label>
                    {mode === 'login' && (
                      <button
                        id="btn-auth-forgot"
                        type="button"
                        className="link-button"
                        style={{ fontSize: '13px' }}
                        onClick={() => switchMode('forgot')}
                      >
                        Forgot password?
                      </button>
                    )}
                  </div>
                  <input
                    id="input-auth-password"
                    type="password"
                    className="input"
                    autoComplete={isNewPassword ? 'new-password' : 'current-password'}
                    minLength={isNewPassword ? 10 : 1}
                    maxLength={72}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    autoFocus={mode === 'reset'}
                  />
                  {isNewPassword && <div className="field-hint">{PASSWORD_HINT}</div>}
                </div>
              )}

              <button id="btn-auth-submit" type="submit" className="btn btn-primary btn-block" disabled={busy}>
                {loading ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : submitLabel}
              </button>
            </form>
          )}
        </div>

        <div className="secondary" style={{ marginTop: '16px', fontSize: '13px', textAlign: 'center' }}>
          {mode === 'login' && meta?.registration_open !== false && !replay && (
            <>
              No account yet?{' '}
              <button id="btn-auth-switch-mode" type="button" className="link-button" onClick={() => switchMode('register')}>
                Create one
              </button>
            </>
          )}
          {mode === 'register' && (
            <>
              Already have an account?{' '}
              <button id="btn-auth-switch-mode" type="button" className="link-button" onClick={() => switchMode('login')}>
                Sign in
              </button>
            </>
          )}
          {(mode === 'forgot' || mode === 'reset') && (
            <button type="button" className="link-button" onClick={() => switchMode('login')}>
              Back to sign in
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
