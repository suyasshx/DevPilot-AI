import React, { useState } from 'react';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';
import { auth, AuthUser } from '../services/api';

interface AccountModalProps {
  isOpen: boolean;
  user: AuthUser;
  onClose: () => void;
  onSignedOutEverywhere: () => void;
}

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
    <div className="modal-backdrop" onClick={close}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="account-modal-title" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head" style={{ marginBottom: '8px' }}>
          <h2 id="account-modal-title">Account</h2>
          <button id="btn-close-account-modal" onClick={close} aria-label="Close" className="btn btn-ghost btn-icon">
            <X size={18} strokeWidth={1.5} />
          </button>
        </div>
        <p className="secondary" style={{ fontSize: '13px', marginBottom: '20px' }}>
          Signed in as <span style={{ color: 'var(--text-primary)' }}>{user.username}</span> · {user.email}
        </p>

        {error && (
          <div role="alert" className="notice notice-error" style={{ marginBottom: '16px' }}>
            <AlertCircle size={16} strokeWidth={1.5} />
            <span>{error}</span>
          </div>
        )}
        {notice && (
          <div role="status" className="notice notice-success" style={{ marginBottom: '16px' }}>
            <CheckCircle2 size={16} strokeWidth={1.5} />
            <span>{notice}</span>
          </div>
        )}

        {user.is_demo ? (
          <p className="secondary" style={{ fontSize: '14px', lineHeight: '22px' }}>
            This is a temporary demo workspace, so password and session settings are turned off. It is deleted after 24
            hours. Create a regular account to keep your work.
          </p>
        ) : (
          <>
            <form onSubmit={handleChangePassword} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
              <h3 className="card-title">Change password</h3>
              <div className="field">
                <label htmlFor="input-current-password" className="field-label">Current password</label>
                <input id="input-current-password" type="password" className="input" autoComplete="current-password" maxLength={256} value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required />
              </div>
              <div className="field">
                <label htmlFor="input-new-password" className="field-label">New password</label>
                <input id="input-new-password" type="password" className="input" autoComplete="new-password" minLength={10} maxLength={72} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required />
                <div className="field-hint">At least 10 characters, using 3 of: lowercase, uppercase, digits, symbols</div>
              </div>
              <div>
                <button id="btn-change-password" type="submit" className="btn btn-primary" disabled={loading}>
                  {loading ? 'Saving' : 'Change password'}
                </button>
              </div>
            </form>

            <div style={{ borderTop: '1px solid var(--border)', marginTop: '24px', paddingTop: '20px' }}>
              <h3 className="card-title">Sessions</h3>
              <p className="secondary" style={{ fontSize: '13px', margin: '4px 0 12px' }}>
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
