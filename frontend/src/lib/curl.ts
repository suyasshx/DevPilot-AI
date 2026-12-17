/** Build a copy-pasteable cURL command from a stored (sanitised) test request. */
export interface StoredRequest {
  method?: string;
  url?: string;
  headers?: Record<string, string>;
  query_params?: Record<string, unknown>;
  body?: unknown;
}

const quote = (s: string) => `'${s.replace(/'/g, `'\\''`)}'`;

export function buildCurl(req: StoredRequest): string {
  const method = (req.method || 'GET').toUpperCase();
  let url = req.url || '';
  const query = Object.entries(req.query_params || {}).filter(([, v]) => v !== undefined && v !== null);
  if (query.length) {
    const qs = new URLSearchParams(query.map(([k, v]) => [k, String(v)])).toString();
    url += (url.includes('?') ? '&' : '?') + qs;
  }
  const lines = [`curl -X ${method} ${quote(url)}`];
  for (const [name, value] of Object.entries(req.headers || {})) {
    // Stored evidence masks credentials; leave a placeholder the user fills in.
    const v = /^\*+$/.test(value) ? (name.toLowerCase() === 'authorization' ? 'Bearer $TOKEN' : '$SECRET') : value;
    if (name.toLowerCase() === 'authorization' && value === '') continue;
    lines.push(`  -H ${quote(`${name}: ${v}`)}`);
  }
  const hasBody = req.body !== undefined && req.body !== null && !(typeof req.body === 'object' && Object.keys(req.body as object).length === 0);
  if (hasBody && method !== 'GET') lines.push(`  --data ${quote(JSON.stringify(req.body))}`);
  return lines.join(' \\\n');
}
