import { TestResult } from '../types/api';

export type PathPart = string | number;

/** Expected status code from the executor's evidence line: "... (expected 404)". */
export function expectedStatus(r: Pick<TestResult, 'assertion_evidence'>): number | null {
  for (const line of r.assertion_evidence || []) {
    const m = line.match(/\(expected (\d{3})\)/);
    if (m) return Number(m[1]);
  }
  return null;
}

/** "body.items[0].price" → ["items", 0, "price"] (relative to the response body). */
export function parsePath(dotted: string): PathPart[] {
  const parts: PathPart[] = [];
  const re = /([^.[\]]+)|\[(\d+)\]/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(dotted))) parts.push(m[2] !== undefined ? Number(m[2]) : m[1]);
  return parts[0] === 'body' ? parts.slice(1) : parts;
}

export interface Violation {
  path: PathPart[];
  message: string;
}

/**
 * Response-body fields named in failed schema checks, e.g.
 * "Response schema check FAILED: body.items[0].price: expected number, got str ('9.99')".
 */
export function violations(r: Pick<TestResult, 'assertion_evidence'>): Violation[] {
  const out: Violation[] = [];
  for (const line of r.assertion_evidence || []) {
    if (!/schema check failed/i.test(line)) continue;
    const re = /\b(body(?:\.[A-Za-z_$][\w$-]*|\[\d+\])*)\s*:\s*([^;]+?)(?=;\s*body|$)/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line))) out.push({ path: parsePath(m[1]), message: m[2].trim() });
  }
  return out;
}

export const samePath = (a: PathPart[], b: PathPart[]) => a.length === b.length && a.every((p, i) => p === b[i]);
