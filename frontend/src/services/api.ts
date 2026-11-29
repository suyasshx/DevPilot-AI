import {
  Project,
  ApiSpecification,
  ApiEndpoint,
  KnowledgeDocument,
  TestRun,
  TestResult,
  WorkflowLaunchPayload,
} from '../types/api';

const BASE_URL = '/api/v1';

// ---------------------------------------------------------------------------
// Authentication
// ---------------------------------------------------------------------------
// The access token is kept in sessionStorage: it is cleared when the tab closes and is
// never sent automatically by the browser (so no CSRF exposure). It expires server-side.
const TOKEN_KEY = 'devpilot.accessToken';
export const UNAUTHORIZED_EVENT = 'devpilot:unauthorized';

export interface AuthUser {
  id: string;
  email: string;
  username: string;
  is_admin: boolean;
  created_at: string;
}

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: AuthUser;
}

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function setToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable (private mode): user simply has to log in again */
  }
}

/** Turn a FastAPI error body (string or validation list) into a readable message. */
async function errorMessage(res: Response, fallback: string): Promise<string> {
  const body = await res.json().catch(() => ({}));
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { msg?: string }) => (d && typeof d.msg === 'string' ? d.msg.replace(/^Value error, /, '') : ''))
      .filter(Boolean)
      .join(' ') || fallback;
  }
  if (res.status === 429) return 'Too many attempts. Please wait a minute and try again.';
  return fallback;
}

/** fetch() wrapper that attaches the Bearer token and signals the app on 401. */
async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const res = await fetch(input, { ...init, headers });
  if (res.status === 401 && token) {
    setToken(null);
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  return res;
}

export const auth = {
  async login(email: string, password: string): Promise<AuthUser> {
    const res = await fetch(`${BASE_URL}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) throw new Error(await errorMessage(res, 'Login failed'));
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
    return data.user;
  },

  async register(email: string, username: string, password: string): Promise<AuthUser> {
    const res = await fetch(`${BASE_URL}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, username, password }),
    });
    if (!res.ok) throw new Error(await errorMessage(res, 'Registration failed'));
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
    return data.user;
  },

  /** Returns the logged-in user, or null if there is no valid session. */
  async me(): Promise<AuthUser | null> {
    if (!getToken()) return null;
    const res = await authFetch(`${BASE_URL}/auth/me`);
    if (!res.ok) return null;
    return res.json();
  },

  logout(): void {
    setToken(null);
  },
};

export const api = {
  // Projects
  async getProjects(): Promise<Project[]> {
    const res = await authFetch(`${BASE_URL}/projects`);
    if (!res.ok) throw new Error('Failed to fetch projects');
    return res.json();
  },

  async createProject(name: string, description?: string): Promise<Project> {
    const res = await authFetch(`${BASE_URL}/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description }),
    });
    if (!res.ok) throw new Error('Failed to create project');
    return res.json();
  },

  // Specifications
  async getSpecs(projectId: string): Promise<ApiSpecification[]> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/specs`);
    if (!res.ok) throw new Error('Failed to fetch specifications');
    return res.json();
  },

  async uploadSpec(projectId: string, file: File): Promise<ApiSpecification> {
    const formData = new FormData();
    formData.append('file', file);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/specs/upload`, {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to upload specification');
    }
    return res.json();
  },

  // Endpoints
  async getEndpoints(projectId: string, method?: string, tag?: string): Promise<ApiEndpoint[]> {
    const params = new URLSearchParams();
    if (method) params.append('method', method);
    if (tag) params.append('tag', tag);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/endpoints?${params.toString()}`);
    if (!res.ok) throw new Error('Failed to fetch endpoints');
    return res.json();
  },

  // Knowledge Documents
  async getDocuments(projectId: string): Promise<KnowledgeDocument[]> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/knowledge/documents`);
    if (!res.ok) throw new Error('Failed to fetch knowledge documents');
    return res.json();
  },

  async uploadDocument(projectId: string, file: File, docType: string = 'qa_guideline'): Promise<any> {
    const formData = new FormData();
    formData.append('file', file);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/knowledge/upload?doc_type=${encodeURIComponent(docType)}`, {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to upload document');
    }
    return res.json();
  },

  async searchKnowledge(projectId: string, query: string, topK: number = 3): Promise<any[]> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/knowledge/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, top_k: topK }),
    });
    if (!res.ok) throw new Error('Knowledge search failed');
    return res.json();
  },

  // Autonomous QA Workflow
  async launchWorkflow(projectId: string, payload: WorkflowLaunchPayload): Promise<any> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/workflows/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Workflow execution failed');
    }
    return res.json();
  },

  // Test Runs
  async getRuns(projectId: string, status?: string): Promise<{ total: number; items: TestRun[] }> {
    const params = new URLSearchParams();
    if (status) params.append('status', status);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs?${params.toString()}`);
    if (!res.ok) throw new Error('Failed to fetch runs');
    return res.json();
  },

  async getRunDetail(projectId: string, runId: string): Promise<TestRun> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`);
    if (!res.ok) throw new Error('Failed to fetch run detail');
    return res.json();
  },

  async getRunResults(projectId: string, runId: string, status?: string, taxonomy?: string): Promise<{ total: number; items: TestResult[] }> {
    const params = new URLSearchParams();
    if (status) params.append('status', status);
    if (taxonomy) params.append('failure_category', taxonomy);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/results?${params.toString()}`);
    if (!res.ok) throw new Error('Failed to fetch test results');
    return res.json();
  },

  async rerunRun(projectId: string, runId: string, failedOnly: boolean = false, targetBaseUrl?: string): Promise<TestRun> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/rerun`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ failed_only: failedOnly, target_base_url: targetBaseUrl }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Rerun execution failed');
    }
    return res.json();
  },

  // Standalone Report URLs
  getReportHtmlUrl(projectId: string, runId: string): string {
    return `${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/report.html`;
  },

  getReportDownloadUrl(projectId: string, runId: string): string {
    return `${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/report/download`;
  },
};
