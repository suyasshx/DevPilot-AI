import React, { useState } from 'react';
import { LogIn, UserPlus } from 'lucide-react';
import { auth, AuthUser } from '../services/api';

interface AuthViewProps {
  onAuthenticated: (user: AuthUser) => void;
}

const labelStyle: React.CSSProperties = {
  display: 'block',
  fontSize: '0.8rem',
  fontWeight: 600,
  color: 'var(--text-secondary)',
  marginBottom: '6px',
};

export const AuthView: React.FC<AuthViewProps> = ({ onAuthenticated }) => {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isRegister = mode === 'register';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const user = isRegister
        ? await auth.register(email.trim(), username.trim(), password)
        : await auth.login(email.trim(), password);
      setPassword('');
      onAuthenticated(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong');
    } finally {
      setLoading(false);
    }
  };

  const switchMode = () => {
    setMode(isRegister ? 'login' : 'register');
    setError(null);
  };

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
          {isRegister ? <UserPlus size={22} color="var(--accent-cyan)" /> : <LogIn size={22} color="var(--accent-cyan)" />}
          <h1 style={{ fontSize: '1.25rem', fontWeight: 700 }}>{isRegister ? 'Create your account' : 'Sign in to DevPilot AI'}</h1>
        </div>
        <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginBottom: '20px' }}>
          {isRegister ? 'Your projects are private to your account.' : 'Use the email and password you registered with.'}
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
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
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

          {isRegister && (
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

          <div>
            <label htmlFor="input-auth-password" style={labelStyle}>Password</label>
            <input
              id="input-auth-password"
              type="password"
              className="input"
              autoComplete={isRegister ? 'new-password' : 'current-password'}
              minLength={isRegister ? 10 : 1}
              maxLength={72}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            {isRegister && (
              <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '6px' }}>
                At least 10 characters, with 3 of: lowercase, uppercase, digit, symbol.
              </div>
            )}
          </div>

          <button id="btn-auth-submit" type="submit" className="btn btn-primary" disabled={loading}>
            {loading ? 'Please wait...' : isRegister ? 'Create account' : 'Sign in'}
          </button>
        </form>

        <div style={{ marginTop: '18px', fontSize: '0.85rem', color: 'var(--text-secondary)', textAlign: 'center' }}>
          {isRegister ? 'Already have an account?' : "Don't have an account?"}{' '}
          <button
            id="btn-auth-switch-mode"
            type="button"
            onClick={switchMode}
            style={{ background: 'none', border: 'none', color: 'var(--accent-cyan)', cursor: 'pointer', fontWeight: 600, padding: 0 }}
          >
            {isRegister ? 'Sign in' : 'Create one'}
          </button>
        </div>
      </div>
    </div>
  );
};
