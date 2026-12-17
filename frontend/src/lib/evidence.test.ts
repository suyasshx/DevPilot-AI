import { describe, expect, it } from 'vitest';
import { expectedStatus, parsePath, samePath, violations } from './evidence';
import { SCHEMA_EVIDENCE } from '../test/fixtures';

describe('expectedStatus', () => {
  it('reads the expected code from the status check', () => {
    expect(expectedStatus({ assertion_evidence: ['Status code check FAILED: Received HTTP 500 (expected 404)'] })).toBe(404);
  });
  it('returns null when no status check was recorded', () => {
    expect(expectedStatus({ assertion_evidence: [] })).toBeNull();
  });
});

describe('parsePath', () => {
  it('turns dotted paths into keys and indexes, relative to the body', () => {
    expect(parsePath('body.items[0].price')).toEqual(['items', 0, 'price']);
    expect(parsePath('body')).toEqual([]);
  });
});

describe('violations', () => {
  it('extracts every failing field and its reason', () => {
    const v = violations({ assertion_evidence: SCHEMA_EVIDENCE });
    expect(v).toHaveLength(2);
    expect(v[0]).toEqual({ path: ['items', 0, 'price'], message: "expected number, got str ('9.99')" });
    expect(samePath(v[1].path, ['items', 2, 'price'])).toBe(true);
  });
  it('ignores passing schema checks', () => {
    expect(violations({ assertion_evidence: ['Response schema check PASSED: body matches the documented schema.'] })).toEqual([]);
  });
});
