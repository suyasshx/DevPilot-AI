import React, { useState } from 'react';
import { Upload, Plus, Search, FileText, Bug, ShieldCheck, CheckCircle2, AlertCircle, Loader2 } from 'lucide-react';
import { Project, KnowledgeDocument } from '../types/api';
import { api } from '../services/api';

interface KnowledgeViewProps {
  project: Project;
  documents: KnowledgeDocument[];
  onDocumentAdded: () => void;
}

const DOC_TYPES: Record<string, { label: string; icon: typeof FileText }> = {
  qa_guideline: { label: 'Test rule', icon: FileText },
  bug_report: { label: 'Bug report', icon: Bug },
  auth_rule: { label: 'Auth rule', icon: ShieldCheck },
};

const docType = (t: string) => DOC_TYPES[t] || { label: t.replace(/_/g, ' '), icon: FileText };

export const KnowledgeView: React.FC<KnowledgeViewProps> = ({ project, documents, onDocumentAdded }) => {
  const [activeTab, setActiveTab] = useState<'docs' | 'search'>('docs');
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [showAddForm, setShowAddForm] = useState(false);
  const [docTitle, setDocTitle] = useState('');
  const [newDocType, setNewDocType] = useState('qa_guideline');
  const [docContent, setDocContent] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [searchResults, setSearchResults] = useState<any[]>([]);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError(null);
    setSuccess(null);
    try {
      await api.uploadDocument(project.id, file, newDocType);
      setSuccess(`Added ${file.name}`);
      onDocumentAdded();
    } catch (err: any) {
      setError(err.message || 'The file could not be added');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docTitle.trim() || !docContent.trim()) return;
    setUploading(true);
    setError(null);
    setSuccess(null);
    try {
      const blob = new Blob([docContent], { type: 'text/markdown' });
      const file = new File([blob], `${docTitle.toLowerCase().replace(/\s+/g, '_')}.md`);
      await api.uploadDocument(project.id, file, newDocType);
      setSuccess(`Added ${docTitle}`);
      setDocTitle('');
      setDocContent('');
      setShowAddForm(false);
      onDocumentAdded();
    } catch (err: any) {
      setError(err.message || 'The document could not be saved');
    } finally {
      setUploading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    setSearching(true);
    try {
      setSearchResults(await api.searchKnowledge(project.id, searchQuery, 4));
      setSearched(true);
    } catch (err: any) {
      setError(`Search failed: ${err.message}`);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1 tabIndex={-1}>Knowledge</h1>
          <p className="lead">
            Test rules, past bug reports and auth rules for {project.name}. Before writing tests for an endpoint, the agent
            retrieves the passages most relevant to it.
          </p>
        </div>
        <div className="actions">
          <button id="btn-toggle-add-doc" className="btn btn-secondary" onClick={() => setShowAddForm(!showAddForm)}>
            <Plus size={16} strokeWidth={1.5} />
            Write a rule
          </button>
          <label htmlFor="doc-file-input" className="btn btn-primary" style={{ cursor: uploading ? 'wait' : 'pointer' }}>
            {uploading ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Upload size={16} strokeWidth={1.5} />}
            {uploading ? 'Indexing' : 'Upload file'}
          </label>
          <input
            id="doc-file-input"
            type="file"
            accept=".md,.txt,.json"
            style={{ display: 'none' }}
            onChange={handleFileUpload}
            disabled={uploading}
          />
        </div>
      </header>

      {error && (
        <div className="notice notice-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} />
          <span>{error}</span>
        </div>
      )}
      {success && (
        <div className="notice notice-success" role="status">
          <CheckCircle2 size={16} strokeWidth={1.5} />
          <span>{success}</span>
        </div>
      )}

      {showAddForm && (
        <form onSubmit={handleManualSubmit} className="card" style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <h2 className="card-title">New document</h2>
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 1fr)', gap: '16px' }}>
            <div className="field">
              <label htmlFor="input-doc-title" className="field-label">
                Title
              </label>
              <input
                id="input-doc-title"
                type="text"
                className="input"
                placeholder="Order quantity rules"
                value={docTitle}
                onChange={(e) => setDocTitle(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="select-doc-type" className="field-label">
                Type
              </label>
              <select id="select-doc-type" className="select" value={newDocType} onChange={(e) => setNewDocType(e.target.value)}>
                <option value="qa_guideline">Test rule</option>
                <option value="bug_report">Bug report</option>
                <option value="auth_rule">Auth rule</option>
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="textarea-doc-content" className="field-label">
              Content
            </label>
            <textarea
              id="textarea-doc-content"
              className="textarea"
              rows={6}
              placeholder="Markdown or plain text: validation rules, edge cases, steps to reproduce a past bug"
              value={docContent}
              onChange={(e) => setDocContent(e.target.value)}
              required
            />
          </div>
          <div className="actions" style={{ justifyContent: 'flex-end' }}>
            <button type="button" className="btn btn-ghost" onClick={() => setShowAddForm(false)}>
              Cancel
            </button>
            <button id="btn-save-doc" type="submit" className="btn btn-primary" disabled={uploading}>
              {uploading ? 'Saving' : 'Save'}
            </button>
          </div>
        </form>
      )}

      <section className="card card-flush">
        <div style={{ padding: '12px 20px', borderBottom: '1px solid var(--border)' }}>
          <div className="seg" role="tablist">
            <button
              id="tab-btn-docs"
              role="tab"
              aria-selected={activeTab === 'docs'}
              className={activeTab === 'docs' ? 'active' : ''}
              onClick={() => setActiveTab('docs')}
            >
              Documents<span className="count">{documents.length}</span>
            </button>
            <button
              id="tab-btn-search"
              role="tab"
              aria-selected={activeTab === 'search'}
              className={activeTab === 'search' ? 'active' : ''}
              onClick={() => setActiveTab('search')}
            >
              Try a search
            </button>
          </div>
        </div>

        {activeTab === 'docs' ? (
          documents.length === 0 ? (
            <div className="empty">No documents yet. Upload a Markdown file or write a rule</div>
          ) : (
            <div className="list">
              {documents.map((doc) => {
                const t = docType(doc.doc_type);
                const Icon = t.icon;
                return (
                  <div key={doc.id} className="list-row">
                    <Icon size={16} strokeWidth={1.5} className="muted" style={{ flexShrink: 0 }} />
                    <span style={{ flex: 1, minWidth: 0 }}>{doc.title}</span>
                    <span className="secondary" style={{ fontSize: '13px', width: '96px' }}>
                      {t.label}
                    </span>
                    <span className="mono muted num" style={{ fontSize: '12px', width: '80px', textAlign: 'right' }}>
                      {doc.chunks_count ? `${doc.chunks_count} chunk${doc.chunks_count === 1 ? '' : 's'}` : 'indexed'}
                    </span>
                  </div>
                );
              })}
            </div>
          )
        ) : (
          <div style={{ padding: '20px' }}>
            <form onSubmit={handleSearch} style={{ display: 'flex', gap: '8px', marginBottom: '20px' }}>
              <div className="input-icon" style={{ flex: 1 }}>
                <Search size={14} strokeWidth={1.5} />
                <input
                  id="input-rag-search"
                  type="text"
                  className="input"
                  placeholder="Negative quantity on orders"
                  aria-label="Scenario to search for"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>
              <button id="btn-submit-rag-search" type="submit" className="btn btn-secondary" disabled={searching || !searchQuery.trim()}>
                {searching ? 'Searching' : 'Search'}
              </button>
            </form>

            {searchResults.length > 0 ? (
              <ol style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '12px' }}>
                {searchResults.map((item, idx) => (
                  <li key={idx} style={{ borderLeft: '2px solid var(--border-strong)', paddingLeft: '16px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                      <span className="section-label">Passage {idx + 1}</span>
                      <span className="mono muted num" style={{ fontSize: '12px' }}>
                        {typeof item.relevance_score === 'number' ? `score ${item.relevance_score.toFixed(3)}` : ''}
                      </span>
                    </div>
                    <p style={{ fontSize: '13px', whiteSpace: 'pre-wrap', lineHeight: '20px' }}>{item.chunk_text}</p>
                  </li>
                ))}
              </ol>
            ) : (
              <div className="empty" style={{ padding: '24px 0' }}>
                {searched
                  ? 'Nothing relevant found'
                  : 'Describe a test scenario to see which passages the agent would retrieve for it'}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
