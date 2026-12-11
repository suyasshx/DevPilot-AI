import React, { useState } from 'react';
import { ShieldCheck, X } from 'lucide-react';
import { auth, AuthUser } from '../services/api';

interface AccountModalProps {
  isOpen: boolean;
  user: AuthUser;
  onClose: () => void;
  onSignedOutEverywhere: () => void;
}

const labelStyle: React.CSSProperties = {
  display: 'block',
  fontSize: '0.8rem',
  fontWeight: 600,
  color: 'var(--text-secondary)',
  marginBottom: '6px',
};

export const AccountModal: React.FC<AccountModalProps> = ({ isOpen, user, onClose, onSignedOutEverywhere }) => {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  if (!isOpen) return null;

  const close = () => {
    setCurrentPassword('');
    setNewPassword('');
    setError(null);
    setNotice(null);
    onClose();
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await auth.changePassword(currentPassword, newPassword);
      setCurrentPassword('');
      setNewPassword('');
      setNotice('Password changed. You have been signed out on all other devices.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not change password');
    } finally {
      setLoading(false);
    }
  };

  const handleLogoutAll = async () => {
    if (!window.confirm('Sign out on every device, including this one?')) return;
    setLoading(true);
    setError(null);
    try {
      await auth.logoutAll();
      onSignedOutEverywhere();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign out everywhere');
      setLoading(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="account-modal-title"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'rgba(0, 0, 0, 0.75)',
        backdropFilter: 'blur(6px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
        padding: '16px',
      }}
    >
      <div className="glass-panel" style={{ width: '100%', maxWidth: '460px', padding: '28px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <ShieldCheck size={22} color="var(--accent-cyan)" />
            <h2 id="account-modal-title" style={{ fontSize: '1.25rem', fontWeight: 700 }}>Account & security</h2>
          </div>
          <button
            id="btn-close-account-modal"
            onClick={close}
            aria-label="Close"
            style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}
          >
            <X size={20} />
          </button>
        </div>
        <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginBottom: '20px' }}>
          Signed in as <strong>{user.username}</strong> ({user.email})
        </p>

        {error && (
          <div role="alert" style={{ padding: '10px 14px', borderRadius: '8px', background: 'rgba(239, 68, 68, 0.15)', border: '1px solid var(--accent-red)', color: 'var(--accent-red-bright)', fontSize: '0.85rem', marginBottom: '16px' }}>
            {error}
          </div>
        )}
        {notice && (
          <div role="status" style={{ padding: '10px 14px', borderRadius: '8px', background: 'rgba(16, 185, 129, 0.12)', border: '1px solid var(--accent-green)', color: 'var(--accent-green-bright)', fontSize: '0.85rem', marginBottom: '16px' }}>
            {notice}
          </div>
        )}

        {user.is_demo ? (
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem' }}>
            This is a temporary demo workspace, so password and session settings are turned off.
            It is deleted automatically after 24 hours. Create a regular account to keep your work.
          </p>
        ) : (
        <>
        <form onSubmit={handleChangePassword} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700 }}>Change password</h3>
          <div>
            <label htmlFor="input-current-password" style={labelStyle}>Current password</label>
            <input id="input-current-password" type="password" className="input" autoComplete="current-password" maxLength={256} value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required />
          </div>
          <div>
            <label htmlFor="input-new-password" style={labelStyle}>New password</label>
            <input id="input-new-password" type="password" className="input" autoComplete="new-password" minLength={10} maxLength={72} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required />
            <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '6px' }}>
              At least 10 characters, with 3 of: lowercase, uppercase, digit, symbol.
            </div>
          </div>
          <button id="btn-change-password" type="submit" className="btn btn-primary" disabled={loading}>
            {loading ? 'Please wait...' : 'Change password'}
          </button>
        </form>

        <div style={{ borderTop: '1px solid var(--border-subtle)', marginTop: '22px', paddingTop: '18px' }}>
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '6px' }}>Sessions</h3>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.82rem', marginBottom: '12px' }}>
            Lost a device or think someone else is signed in? This ends every session immediately.
          </p>
          <button id="btn-logout-all" type="button" className="btn btn-danger" onClick={handleLogoutAll} disabled={loading}>
            Sign out all devices
          </button>
        </div>
        </>
        )}
      </div>
    </div>
  );
};
