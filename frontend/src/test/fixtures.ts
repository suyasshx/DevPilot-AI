import { TestResult } from '../types/api';

/** Shaped like real results recorded from the demo's sample API. */
export function result(overrides: Partial<TestResult> = {}): TestResult {
  return {
    id: 'r1',
    run_id: 'run1',
    test_case_id: 'tc1',
    test_id_code: 'TC-POS-ORDERS-004',
    test_name: "'items[0].quantity' below allowed range (-1) is rejected",
    category: 'boundary',
    status: 'failed',
    failure_category: 'contract_violation',
    request_sent_sanitized: {
      method: 'POST',
      url: 'http://127.0.0.1:8010/sample-api/orders',
      headers: { 'Content-Type': 'application/json', Authorization: '***' },
      query_params: {},
      body: { items: [{ product_id: 1, quantity: -1 }], shipping_address: "1 O'Neil Way" },
    },
    response_status_code: 201,
    response_headers_sanitized: { 'content-type': 'application/json' },
    response_body_sanitized: { id: 7, total: -59.98 },
    response_time_ms: 13.8,
    assertion_evidence: ['Status code check FAILED: Received HTTP 201 (expected 422)'],
    ...overrides,
  };
}

export const SCHEMA_EVIDENCE = [
  'Status code check PASSED: Received HTTP 200 (expected 200)',
  "Response schema check FAILED: body.items[0].price: expected number, got str ('9.99'); body.items[2].price: expected number, got str ('4.50')",
];
