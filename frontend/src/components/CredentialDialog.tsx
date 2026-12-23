import React, { useId, useRef, useState } from 'react';
import { Dialog } from './Overlay';

/** Credentials are never stored, so rerunning a run that used one has to ask for it again. */
export const CredentialDialog: React.FC<{ onClose: () => void; onSubmit: (credential: string) => void }> = ({ onClose, onSubmit }) => {
  const titleId = useId();
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState('');
  return (
    <Dialog labelledBy={titleId} onClose={onClose} className="modal" initialFocus={input}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim()) onSubmit(value.trim());
        }}
        style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}
      >
        <div>
          <h2 id={titleId}>Credential for the rerun</h2>
          <p className="secondary" style={{ marginTop: '8px' }}>
            This run signed in to the API. Credentials aren&apos;t stored, so enter it again.
          </p>
        </div>
        <div className="field">
          <label htmlFor="input-rerun-credential" className="field-label">
            Bearer token, API key or user:password
          </label>
          <input
            ref={input}
            id="input-rerun-credential"
            type="password"
            className="input mono"
            autoComplete="off"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </div>
        <div className="actions" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!value.trim()}>
            Rerun
          </button>
        </div>
      </form>
    </Dialog>
  );
};
