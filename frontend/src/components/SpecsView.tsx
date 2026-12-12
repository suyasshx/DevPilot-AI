import React, { useState } from 'react';
import { Upload, Search, ChevronDown, ChevronRight, Play, AlertCircle, CheckCircle2, Lock, Loader2 } from 'lucide-react';
import { Project, ApiSpecification, ApiEndpoint } from '../types/api';
import { api } from '../services/api';

interface SpecsViewProps {
  project: Project;
  specs: ApiSpecification[];
  endpoints: ApiEndpoint[];
  onSpecUploaded: () => void;
  onSelectEndpointForTest: (ep: ApiEndpoint) => void;
}

const METHODS = ['ALL', 'GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

export const SpecsView: React.FC<SpecsViewProps> = ({ project, specs, endpoints, onSpecUploaded, onSelectEndpointForTest }) => {
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [selectedMethod, setSelectedMethod] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedEndpointId, setExpandedEndpointId] = useState<string | null>(null);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    setUploadSuccess(null);
    try {
      const res = await api.uploadSpec(project.id, file);
      setUploadSuccess(`Added ${res.title} (v${res.version})`);
      onSpecUploaded();
    } catch (err: any) {
      setUploadError(err.message || 'The file could not be read as an OpenAPI contract');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const q = searchQuery.toLowerCase();
  const filteredEndpoints = endpoints.filter(
    (ep) =>
      (selectedMethod === 'ALL' || ep.method.toUpperCase() === selectedMethod) &&
      (ep.path.toLowerCase().includes(q) || (ep.summary || '').toLowerCase().includes(q))
  );
  const methodsPresent = METHODS.filter((m) => m === 'ALL' || endpoints.some((ep) => ep.method.toUpperCase() === m));

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Endpoints</h1>
          <p className="lead">
            Upload an OpenAPI 3.x or Swagger 2.0 file (<code>.json</code> or <code>.yaml</code>). The agent reads each
            route's parameters, request body and documented responses from it.
          </p>
        </div>
        <div>
          <label htmlFor="spec-file-input" className="btn btn-primary" style={{ cursor: uploading ? 'wait' : 'pointer' }}>
            {uploading ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Upload size={16} strokeWidth={1.5} />}
            {uploading ? 'Reading contract' : 'Upload contract'}
          </label>
          <input
            id="spec-file-input"
            type="file"
            accept=".json,.yaml,.yml"
            style={{ display: 'none' }}
            onChange={handleFileUpload}
            disabled={uploading}
          />
        </div>
      </header>

      {uploadError && (
        <div className="notice notice-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} />
          <span>{uploadError}</span>
        </div>
      )}
      {uploadSuccess && (
        <div className="notice notice-success" role="status">
          <CheckCircle2 size={16} strokeWidth={1.5} />
          <span>{uploadSuccess}</span>
        </div>
      )}

      <section className="card card-flush">
        <div className="card-header" style={{ padding: '16px 20px', marginBottom: 0, borderBottom: '1px solid var(--border)' }}>
          <div>
            <h2 className="card-title">
              {filteredEndpoints.length} endpoint{filteredEndpoints.length === 1 ? '' : 's'}
            </h2>
            {specs.length > 0 && (
              <div className="card-subtitle">
                {specs.map((s, i) => (
                  <span key={s.id}>
                    {i > 0 && ', '}
                    {s.title} <span className="mono">v{s.version}</span>{' '}
                    <span className="mono" title={s.checksum_sha256}>
                      · {s.checksum_sha256.substring(0, 8)}
                    </span>
                  </span>
                ))}
              </div>
            )}
          </div>
          <div className="actions">
            <div className="seg" role="tablist" aria-label="Filter by method">
              {methodsPresent.map((m) => (
                <button
                  key={m}
                  id={`filter-method-${m}`}
                  role="tab"
                  aria-selected={selectedMethod === m}
                  className={`${selectedMethod === m ? 'active' : ''}${m === 'ALL' ? '' : ' mono'}`}
                  style={m === 'ALL' ? undefined : { fontSize: '12px' }}
                  onClick={() => setSelectedMethod(m)}
                >
                  {m === 'ALL' ? 'All' : m}
                </button>
              ))}
            </div>
            <div className="input-icon" style={{ width: '200px' }}>
              <Search size={14} strokeWidth={1.5} />
              <input
                id="input-search-endpoints"
                type="text"
                className="input"
                placeholder="Search"
                aria-label="Search endpoints"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>
        </div>

        {filteredEndpoints.length === 0 ? (
          <div className="empty">
            {endpoints.length === 0 ? 'No endpoints yet. Upload an OpenAPI contract to list them here' : 'No endpoints match'}
          </div>
        ) : (
          <div className="list">
            {filteredEndpoints.map((ep) => {
              const isExpanded = expandedEndpointId === ep.id;
              return (
                <div key={ep.id} style={{ borderTop: '1px solid var(--border)' }} className="endpoint">
                  <div
                    className="list-row clickable"
                    style={{ borderTop: 'none' }}
                    role="button"
                    tabIndex={0}
                    aria-expanded={isExpanded}
                    onClick={() => setExpandedEndpointId(isExpanded ? null : ep.id)}
                    onKeyDown={(e) => {
                      // Only the row itself: keys pressed on the nested Run agent button keep their native click.
                      if (e.target !== e.currentTarget) return;
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setExpandedEndpointId(isExpanded ? null : ep.id);
                      }
                    }}
                  >
                    {isExpanded ? (
                      <ChevronDown size={16} strokeWidth={1.5} className="muted" style={{ flexShrink: 0 }} />
                    ) : (
                      <ChevronRight size={16} strokeWidth={1.5} className="muted" style={{ flexShrink: 0 }} />
                    )}
                    <span className="method">{ep.method}</span>
                    <span className="path">{ep.path}</span>
                    {ep.auth_required && (
                      <span title="Requires authentication" style={{ display: 'inline-flex' }}>
                        <Lock size={14} strokeWidth={1.5} className="muted" />
                      </span>
                    )}
                    <span
                      className="secondary"
                      style={{ fontSize: '13px', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                    >
                      {ep.summary}
                    </span>
                    <button
                      id={`btn-test-endpoint-${ep.id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectEndpointForTest(ep);
                      }}
                      className="btn btn-ghost btn-sm"
                    >
                      <Play size={14} strokeWidth={1.5} />
                      Run agent
                    </button>
                  </div>

                  {isExpanded && (
                    <div
                      style={{
                        padding: '4px 20px 20px 52px',
                        display: 'grid',
                        gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
                        gap: '16px',
                      }}
                    >
                      <div className="field">
                        <span className="field-label">Parameters</span>
                        <pre className="code-block">{JSON.stringify(ep.parameters_schema || [], null, 2)}</pre>
                      </div>
                      <div className="field">
                        <span className="field-label">Request body</span>
                        <pre className="code-block">{JSON.stringify(ep.request_body_schema || {}, null, 2)}</pre>
                      </div>
                      <div className="field">
                        <span className="field-label">Documented responses</span>
                        <pre className="code-block">{JSON.stringify(ep.responses_schema || {}, null, 2)}</pre>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
};
