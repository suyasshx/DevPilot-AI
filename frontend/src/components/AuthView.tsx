import React, { useEffect, useRef, useState } from 'react';
import { KeyRound, LogIn, MailCheck, PlayCircle, UserPlus } from 'lucide-react';
import { auth, AuthUser, PublicMeta } from '../services/api';
import { LIVE_DEMO_URL } from '../services/replay';

interface AuthViewProps {
  onAuthenticated: (user: AuthUser) => void;
  meta?: PublicMeta | null;
}

type Mode = 'login' | 'register' | 'forgot' | 'reset' | 'verify';

const labelStyle: React.CSSProperties = {
  display: 'block',
  fontSize: '0.8rem',
  fontWeight: 600,
  color: 'var(--text-secondary)',
  marginBottom: '6px',
};

const linkButtonStyle: React.CSSProperties = {
  background: 'none',
  border: 'none',
  color: 'var(--accent-cyan)',
  cursor: 'pointer',
  fontWeight: 600,
  padding: 0,
  fontSize: 'inherit',
};

const PASSWORD_HINT = 'At least 10 characters, with 3 of: lowercase, uppercase, digit, symbol.';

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
  login: 'Sign in to DevPilot AI',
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
      setError(err instanceof Error ? err.message : 'Could not start the demo');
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

  const Icon = { login: LogIn, register: UserPlus, forgot: KeyRound, reset: KeyRound, verify: MailCheck }[mode];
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

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'var(--bg-base)',
        padding: '16px',
      }}
    >
      <div className="glass-panel" style={{ width: '100%', maxWidth: '420px', padding: '28px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '6px' }}>
          <Icon size={22} color="var(--accent-cyan)" />
          <h1 style={{ fontSize: '1.25rem', fontWeight: 700 }}>{meta?.replay ? 'DevPilot AI demo' : TITLES[mode]}</h1>
        </div>
        <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginBottom: '20px' }}>
          {mode === 'login' && (meta?.replay
            ? 'An autonomous agent that tests APIs from their OpenAPI contract.'
            : 'Use the email and password you registered with.')}
          {mode === 'register' && 'Your projects are private to your account.'}
          {mode === 'forgot' && "Enter your account's email and we'll send you a reset link."}
          {mode === 'reset' && 'This will sign you out on every other device.'}
          {mode === 'verify' && 'One moment...'}
        </p>

        {error && (
          <div
            role="alert"
            style={{
              padding: '10px 14px',
              borderRadius: '8px',
              background: 'rgba(239, 68, 68, 0.15)',
              border: '1px solid var(--accent-red)',
              color: 'var(--accent-red-bright)',
              fontSize: '0.85rem',
              marginBottom: '16px',
            }}
          >
            {error}
            {needsVerification && (
              <div style={{ marginTop: '6px' }}>
                <button type="button" style={linkButtonStyle} onClick={resendVerification}>
                  Resend confirmation email
                </button>
              </div>
            )}
          </div>
        )}

        {notice && (
          <div
            role="status"
            style={{
              padding: '10px 14px',
              borderRadius: '8px',
              background: 'rgba(16, 185, 129, 0.12)',
              border: '1px solid var(--accent-green)',
              color: 'var(--accent-green-bright)',
              fontSize: '0.85rem',
              marginBottom: '16px',
            }}
          >
            {notice}
          </div>
        )}

        {meta?.demo_mode && mode === 'login' && (
          <div style={{ marginBottom: '20px' }}>
            <button
              id="btn-try-demo"
              type="button"
              className="btn btn-primary"
              onClick={startDemo}
              disabled={busy}
              style={{ width: '100%', padding: '12px', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px' }}
            >
              <PlayCircle size={18} />
              {startingDemo
                ? 'Preparing your demo workspace...'
                : meta.replay
                  ? 'Open the demo'
                  : 'Try the live demo (no sign-up)'}
            </button>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '8px', textAlign: 'center' }}>
              {meta.replay
                ? 'A recorded session of the real agent testing a sample API with 4 planted bugs.'
                : 'Opens a private, temporary workspace with a sample API that has 4 planted bugs.'}
            </p>
            {meta.replay && LIVE_DEMO_URL && (
              <p style={{ fontSize: '0.8rem', marginTop: '10px', textAlign: 'center' }}>
                <a href={LIVE_DEMO_URL} style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>
                  Prefer the live version? Run the agent for real
                </a>
              </p>
            )}
            {!meta.replay && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '18px', color: 'var(--text-muted)', fontSize: '0.75rem' }}>
                <span style={{ flex: 1, height: '1px', background: 'var(--border-subtle)' }} />
                or sign in
                <span style={{ flex: 1, height: '1px', background: 'var(--border-subtle)' }} />
              </div>
            )}
          </div>
        )}

        {mode !== 'verify' && !meta?.replay && (
          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {showEmail && (
              <div>
                <label htmlFor="input-auth-email" style={labelStyle}>Email</label>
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
              <div>
                <label htmlFor="input-auth-username" style={labelStyle}>Username</label>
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
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                  <label htmlFor="input-auth-password" style={labelStyle}>
                    {mode === 'reset' ? 'New password' : 'Password'}
                  </label>
                  {mode === 'login' && (
                    <button
                      id="btn-auth-forgot"
                      type="button"
                      style={{ ...linkButtonStyle, fontSize: '0.78rem' }}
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
                {isNewPassword && (
                  <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '6px' }}>{PASSWORD_HINT}</div>
                )}
              </div>
            )}

            <button id="btn-auth-submit" type="submit" className="btn btn-primary" disabled={busy}>
              {loading ? 'Please wait...' : submitLabel}
            </button>
          </form>
        )}

        <div style={{ marginTop: '18px', fontSize: '0.85rem', color: 'var(--text-secondary)', textAlign: 'center' }}>
          {mode === 'login' && meta?.registration_open !== false && !meta?.replay && (
            <>
              Don&apos;t have an account?{' '}
              <button id="btn-auth-switch-mode" type="button" style={linkButtonStyle} onClick={() => switchMode('register')}>
                Create one
              </button>
            </>
          )}
          {mode === 'register' && (
            <>
              Already have an account?{' '}
              <button id="btn-auth-switch-mode" type="button" style={linkButtonStyle} onClick={() => switchMode('login')}>
                Sign in
              </button>
            </>
          )}
          {(mode === 'forgot' || mode === 'reset') && (
            <button type="button" style={linkButtonStyle} onClick={() => switchMode('login')}>
              Back to sign in
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
