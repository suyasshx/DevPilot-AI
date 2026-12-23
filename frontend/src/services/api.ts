import {
  Project,
  ApiSpecification,
  ApiEndpoint,
  KnowledgeDocument,
  TestRun,
  TestResult,
  RunStartPayload,
  StartedRun,
} from '../types/api';
import { StreamEvent, readEvents } from '../lib/sse';
import { REPLAY, replayFetch } from './replay';

const BASE_URL = '/api/v1';

// In replay builds (static GitHub Pages demo) every API call is answered from a recording.
const httpFetch: (input: string, init?: RequestInit) => Promise<Response> = REPLAY
  ? replayFetch
  : (input, init) => fetch(input, init);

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
  email_verified: boolean;
  is_demo?: boolean;
  created_at: string;
}

export interface PublicMeta {
  demo_mode: boolean;
  demo_target_base_url: string | null;
  registration_open: boolean;
  /** True on the static replay site. */
  replay?: boolean;
}

/** Public, non-sensitive server settings (demo mode, sign-up availability). */
export async function getMeta(): Promise<PublicMeta> {
  try {
    const res = await httpFetch(`${BASE_URL}/meta`);
    if (res.ok) return await res.json();
  } catch {
    /* fall through */
  }
  return { demo_mode: false, demo_target_base_url: null, registration_open: true };
}

export type RegisterResult = { user: AuthUser } | { pendingMessage: string };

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

/** POST JSON to a public auth endpoint and return its { message }. */
async function postMessage(path: string, body: unknown, fallback: string): Promise<string> {
  const res = await httpFetch(`${BASE_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorMessage(res, fallback));
  const data: { message?: string } = await res.json().catch(() => ({}));
  return data.message || 'Done.';
}

/** fetch() wrapper that attaches the Bearer token and signals the app on 401. */
async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const res = await httpFetch(input, { ...init, headers });
  if (res.status === 401 && token) {
    setToken(null);
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  return res;
}

export const auth = {
  async login(email: string, password: string): Promise<AuthUser> {
    const res = await httpFetch(`${BASE_URL}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) throw new Error(await errorMessage(res, 'Login failed'));
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
    return data.user;
  },

  /** Registers; when email confirmation is required the server answers 202 with a message. */
  async register(email: string, username: string, password: string): Promise<RegisterResult> {
    const res = await httpFetch(`${BASE_URL}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, username, password }),
    });
    if (!res.ok) throw new Error(await errorMessage(res, 'Registration failed'));
    if (res.status === 202) {
      const body: { message: string } = await res.json();
      return { pendingMessage: body.message };
    }
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
    return { user: data.user };
  },

  /** Starts a live-demo session in a fresh, throwaway account with a showcase project. */
  async startDemo(): Promise<AuthUser> {
    const res = await httpFetch(`${BASE_URL}/auth/demo`, { method: 'POST' });
    if (!res.ok) throw new Error(await errorMessage(res, 'Could not start the demo'));
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
    return data.user;
  },

  async requestPasswordReset(email: string): Promise<string> {
    return postMessage('/auth/password-reset/request', { email }, 'Could not send reset email');
  },

  async confirmPasswordReset(token: string, newPassword: string): Promise<string> {
    return postMessage('/auth/password-reset/confirm', { token, new_password: newPassword }, 'Could not reset password');
  },

  async confirmEmail(token: string): Promise<string> {
    return postMessage('/auth/verify-email/confirm', { token }, 'Could not confirm email');
  },

  async resendVerification(email: string): Promise<string> {
    return postMessage('/auth/verify-email/resend', { email }, 'Could not resend email');
  },

  /** Changes the password; other sessions are signed out and this one gets a fresh token. */
  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    const res = await authFetch(`${BASE_URL}/auth/change-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    if (!res.ok) throw new Error(await errorMessage(res, 'Could not change password'));
    const data: TokenResponse = await res.json();
    setToken(data.access_token);
  },

  /** Revokes every session, including this one. */
  async logoutAll(): Promise<void> {
    const res = await authFetch(`${BASE_URL}/auth/logout-all`, { method: 'POST' });
    if (!res.ok && res.status !== 401) throw new Error(await errorMessage(res, 'Could not sign out everywhere'));
    setToken(null);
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
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/knowledge`);
    if (!res.ok) throw new Error('Failed to fetch knowledge documents');
    return res.json();
  },

  async uploadDocument(projectId: string, file: File, docType: string = 'qa_guideline'): Promise<any> {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('doc_type', docType);
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/knowledge/upload`, {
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
    if (!res.ok) throw new Error(await errorMessage(res, 'Knowledge search failed'));
    const data = await res.json();
    return Array.isArray(data?.results) ? data.results : [];
  },

  // Runs. They continue on the server whether or not anyone is watching.
  async startRun(projectId: string, payload: RunStartPayload): Promise<StartedRun> {
    return this.postRun(projectId, '', payload, 'The run could not be started');
  },

  /** Repeats a run's tests. Credentials aren't stored, so runs that used one need it again. */
  async startRerun(projectId: string, runId: string, credential?: string): Promise<StartedRun> {
    const body = { failed_only: false, auth_token_override: credential || undefined };
    return this.postRun(projectId, `/${encodeURIComponent(runId)}/rerun/start`, body, 'The rerun could not be started');
  },

  async cancelRun(projectId: string, runId: string): Promise<StartedRun> {
    return this.postRun(projectId, `/${encodeURIComponent(runId)}/cancel`, {}, 'The run could not be stopped');
  },

  async postRun(projectId: string, path: string, body: unknown, fallback: string): Promise<StartedRun> {
    const res = await authFetch(`${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await errorMessage(res, fallback));
    return res.json();
  },

  /**
   * Passes on a run's events as they happen and resolves with its final status. If the stream
   * drops (a proxy, a sleeping laptop), it falls back to asking for the status.
   */
  async followRun(projectId: string, runId: string, onEvent: (e: StreamEvent) => void, signal: AbortSignal): Promise<string> {
    const base = `${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`;
    let final = '';
    try {
      const res = await authFetch(`${base}/stream`, { signal });
      if (res.ok) {
        await readEvents(res, (e) => {
          if (signal.aborted) return;
          if (['completed', 'failed', 'cancelled'].includes(e.type)) final = e.type;
          onEvent(e);
        });
      }
    } catch (err) {
      if (signal.aborted) throw err;
    }
    while (!final && !signal.aborted) {
      const { status } = await this.getRunDetail(projectId, runId);
      if (['completed', 'failed', 'cancelled'].includes(status)) {
        final = status;
        onEvent({ type: status, data: {} });
      } else {
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
    }
    return final;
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

  /** Every result of a run: whole-API runs have more than fit in one page. */
  async getRunResults(projectId: string, runId: string): Promise<TestResult[]> {
    const items: TestResult[] = [];
    for (;;) {
      const res = await authFetch(
        `${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/results?limit=200&skip=${items.length}`,
      );
      if (!res.ok) throw new Error('Failed to fetch test results');
      const page: { total: number; items: TestResult[] } = await res.json();
      items.push(...page.items);
      if (items.length >= page.total || page.items.length === 0) return items;
    }
  },

  // Standalone HTML reports. Browser links can't carry the Authorization header, so we
  // request a short-lived link that only grants access to this one report.
  async openReport(projectId: string, runId: string, mode: 'view' | 'download'): Promise<void> {
    // Open the tab synchronously (inside the click) so popup blockers allow it.
    const win = mode === 'view' ? window.open('', '_blank') : null;
    try {
      const res = await authFetch(
        `${BASE_URL}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/report-link`,
        { method: 'POST' },
      );
      if (!res.ok) throw new Error(await errorMessage(res, 'Could not open report'));
      const link: { view_url: string; download_url: string } = await res.json();
      if (mode === 'view' && win) {
        win.opener = null;
        win.location.href = link.view_url;
      } else {
        const a = document.createElement('a');
        a.href = link.download_url;
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
    } catch (err) {
      win?.close();
      throw err;
    }
  },
};
