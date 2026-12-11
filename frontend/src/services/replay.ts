/**
 * Replay mode (static demo on GitHub Pages).
 *
 * When built with VITE_REPLAY=true, the dashboard answers its API calls from a recording of
 * a real DevPilot AI session (created by scripts/capture_replay.py) instead of a server.
 * Reading works everywhere; launching the agent replays a real recorded run; anything that
 * would change data explains that this is a read-only replay.
 */

export const REPLAY = import.meta.env.VITE_REPLAY === 'true';
export const LIVE_DEMO_URL: string = import.meta.env.VITE_LIVE_DEMO_URL || '';

const READ_ONLY =
  'This is a read-only replay of a recorded session.' +
  (LIVE_DEMO_URL ? ` Open the live demo (${LIVE_DEMO_URL}) to run the agent for real.` : '');

interface ReplayData {
  recorded_at: string;
  demo_target_base_url: string;
  user: Record<string, unknown>;
  projects: Array<Record<string, unknown>>;
  specs: unknown[];
  endpoints: Array<Record<string, unknown>>;
  documents: unknown[];
  search: Record<string, unknown[]>;
  runs: Array<Record<string, unknown>>;
  run_details: Record<string, Record<string, unknown>>;
  results: Record<string, Array<Record<string, unknown>>>;
  launches: Record<string, { response: unknown; run: Record<string, unknown> }>;
}

let dataPromise: Promise<ReplayData> | null = null;
const launchedRunIds: string[] = [];

function loadData(): Promise<ReplayData> {
  if (!dataPromise) {
    dataPromise = fetch(`${import.meta.env.BASE_URL}replay/data.json`).then((r) => {
      if (!r.ok) throw new Error('Replay data not found');
      return r.json();
    });
  }
  return dataPromise;
}

export async function replayRecordedAt(): Promise<string | null> {
  try {
    return (await loadData()).recorded_at;
  } catch {
    return null;
  }
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function findRun(data: ReplayData, idOrUuid: string): Record<string, unknown> | undefined {
  return Object.values(data.run_details).find((r) => r.id === idOrUuid || r.run_uuid === idOrUuid);
}

/** Drop-in replacement for fetch() that serves /api/v1/* from the recording. */
export async function replayFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method || 'GET').toUpperCase();
  const url = new URL(input, window.location.origin);
  const path = url.pathname.replace(/^.*\/api\/v1/, '');
  const q = url.searchParams;
  const data = await loadData();
  const pid = String(data.projects[0]?.id ?? '');

  // --- Public / auth -------------------------------------------------------
  if (path === '/meta') {
    return json({ demo_mode: true, demo_target_base_url: data.demo_target_base_url, registration_open: false, replay: true });
  }
  if (path === '/auth/demo' && method === 'POST') {
    return json({ access_token: 'replay', token_type: 'bearer', expires_in: 86400, user: data.user }, 201);
  }
  if (path === '/auth/me') return json(data.user);
  if (path.startsWith('/auth/')) return json({ detail: READ_ONLY }, 403);

  // --- Projects --------------------------------------------------------------
  if (path === '/projects') return method === 'GET' ? json(data.projects) : json({ detail: READ_ONLY }, 403);

  const prefix = `/projects/${pid}`;
  if (!path.startsWith(prefix)) return json({ detail: 'Not found' }, 404);
  const sub = path.slice(prefix.length);

  if (sub === '/specs' && method === 'GET') return json(data.specs);
  if (sub === '/endpoints') {
    const m = q.get('method');
    const tag = q.get('tag');
    return json(
      data.endpoints.filter(
        (e) => (!m || e.method === m.toUpperCase()) && (!tag || (e.tags as string[] | undefined)?.includes(tag)),
      ),
    );
  }
  if (sub === '/knowledge' && method === 'GET') return json(data.documents);
  if (sub === '/knowledge/search') {
    const body = JSON.parse(String(init.body || '{}')) as { query?: string };
    const query = (body.query || '').toLowerCase();
    const best =
      Object.keys(data.search).find((k) => k.toLowerCase() === query) ??
      Object.keys(data.search).sort(
        (a, b) =>
          b.split(' ').filter((w) => query.includes(w)).length - a.split(' ').filter((w) => query.includes(w)).length,
      )[0];
    return json({ query: best, total_found: data.search[best]?.length ?? 0, results: data.search[best] ?? [] });
  }

  // --- Agent launch: replay the real recorded run for that endpoint ----------
  if (sub === '/workflows/run' && method === 'POST') {
    const body = JSON.parse(String(init.body || '{}')) as { endpoint_id?: string };
    const launch = body.endpoint_id ? data.launches[body.endpoint_id] : undefined;
    await delay(1800);
    if (!launch) {
      return json({ detail: `No recorded run for this endpoint. ${READ_ONLY}` }, 400);
    }
    if (!launchedRunIds.includes(String(launch.run.id))) launchedRunIds.unshift(String(launch.run.id));
    return json(launch.response, 201);
  }

  // --- Runs ------------------------------------------------------------------
  if (sub === '/runs' && method === 'GET') {
    const launched = launchedRunIds
      .map((id) => Object.values(data.launches).find((l) => l.run.id === id)?.run)
      .filter(Boolean) as Array<Record<string, unknown>>;
    const status = q.get('status');
    const items = [...launched, ...data.runs].filter((r) => !status || r.status === status);
    return json({ total: items.length, items });
  }
  const runMatch = sub.match(/^\/runs\/([^/]+)(\/.*)?$/);
  if (runMatch) {
    const run = findRun(data, decodeURIComponent(runMatch[1]));
    if (!run) return json({ detail: 'Test run not found.' }, 404);
    const rest = runMatch[2] || '';
    if (rest === '' && method === 'GET') return json(run);
    if (rest === '/results') {
      const status = q.get('status');
      const category = q.get('failure_category');
      const items = (data.results[String(run.id)] || []).filter(
        (r) => (!status || r.status === status) && (!category || r.failure_category === category),
      );
      return json({ total: items.length, items });
    }
    if (rest === '/report-link' && method === 'POST') {
      const href = `${import.meta.env.BASE_URL}replay/reports/${run.id}.html`;
      return json({ view_url: href, download_url: href, expires_in: 0 });
    }
  }

  return json({ detail: READ_ONLY }, 403);
}
