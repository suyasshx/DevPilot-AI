import React, { useState } from 'react';
import { X, AlertCircle } from 'lucide-react';
import { api } from '../services/api';
import { Project } from '../types/api';

interface ProjectModalProps {
  isOpen: boolean;
  onClose: () => void;
  onProjectCreated: (p: Project) => void;
}

export const ProjectModal: React.FC<ProjectModalProps> = ({ isOpen, onClose, onProjectCreated }) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const p = await api.createProject(name.trim(), description.trim() || undefined);
      onProjectCreated(p);
      setName('');
      setDescription('');
      onClose();
    } catch (err: any) {
      setError(err.message || 'The project could not be created');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="project-modal-title" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2 id="project-modal-title">New project</h2>
          <button id="btn-close-project-modal" onClick={onClose} className="btn btn-ghost btn-icon" aria-label="Close">
            <X size={18} strokeWidth={1.5} />
          </button>
        </div>

        {error && (
          <div role="alert" className="notice notice-error" style={{ marginBottom: '16px' }}>
            <AlertCircle size={16} strokeWidth={1.5} />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div className="field">
            <label htmlFor="input-project-name" className="field-label">
              Name
            </label>
            <input
              id="input-project-name"
              type="text"
              className="input"
              placeholder="Billing API"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              autoFocus
            />
          </div>
          <div className="field">
            <label htmlFor="input-project-description" className="field-label">
              Description <span className="muted" style={{ fontWeight: 400 }}>optional</span>
            </label>
            <textarea
              id="input-project-description"
              className="textarea"
              rows={3}
              placeholder="What the API does and what the agent should focus on"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div className="modal-foot" style={{ marginTop: '8px' }}>
            <button type="button" className="btn btn-ghost" onClick={onClose} disabled={loading}>
              Cancel
            </button>
            <button id="btn-submit-create-project" type="submit" className="btn btn-primary" disabled={loading || !name.trim()}>
              {loading ? 'Creating' : 'Create project'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
