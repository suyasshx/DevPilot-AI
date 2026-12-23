export interface Project {
  id: string;
  name: string;
  slug: string;
  description?: string;
  created_at?: string;
}

export interface ApiSpecification {
  id: string;
  project_id: string;
  title: string;
  version: string;
  spec_format: string;
  checksum_sha256: string;
  created_at: string;
}

export interface ApiEndpoint {
  id: string;
  spec_id: string;
  path: string;
  method: string;
  summary?: string;
  description?: string;
  parameters_schema: any[];
  request_body_schema: Record<string, any>;
  responses_schema: Record<string, any>;
  auth_required: boolean;
  tags: string[];
}

export interface KnowledgeDocument {
  id: string;
  project_id: string;
  title: string;
  doc_type: string;
  chunks_count?: number;
  created_at?: string;
}

export interface TestEvaluation {
  id?: string;
  run_id?: string;
  structural_validity_rate: number;
  contract_compliance_rate: number;
  pass_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
}

export interface ExecutionLogItem {
  id?: string;
  log_level?: string;
  message: string;
  timestamp?: string;
}

export interface TestResult {
  id: string;
  run_id: string;
  test_case_id: string;
  test_id_code: string;
  test_name: string;
  description?: string | null;
  category: string;
  method?: string | null;
  path?: string | null;
  /** What wrote the test: a model name, or "contract-coverage". */
  source?: string | null;
  requires_review?: boolean;
  status: 'passed' | 'failed' | 'error' | 'skipped';
  failure_category: 'none' | 'contract_violation' | 'execution_error' | 'invalid_test' | 'generation_error' | 'infrastructure_failure';
  request_sent_sanitized: Record<string, any>;
  response_status_code?: number;
  response_headers_sanitized: Record<string, string>;
  response_body_sanitized: any;
  response_time_ms: number;
  assertion_evidence: string[];
  error_message?: string;
  created_at?: string;
}

export interface TestRun {
  id: string;
  project_id: string;
  run_uuid: string;
  target_base_url: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  parent_run_id?: string;
  started_at?: string;
  completed_at?: string;
  duration_seconds?: number;
  total_tests: number;
  passed_tests: number;
  failed_tests: number;
  error_tests: number;
  pass_rate_pct: number;
  summary_metrics: RunMetrics;
  created_at?: string;
  evaluation?: TestEvaluation;
  recent_logs?: ExecutionLogItem[];
}

/** One statement in the contract, and whether a test checked it. */
export interface CoverageRule {
  id: string;
  label: string;
  group: 'status' | 'response' | 'auth' | 'input' | 'limit' | 'consistency';
  state: 'tested' | 'broken' | 'untested';
  /** Why an untested rule was not tested. */
  reason?: string;
}

export interface CoverageTotals {
  total: number;
  tested: number;
  broken: number;
  percent: number;
}

export interface EndpointCoverage extends CoverageTotals {
  method: string;
  path: string;
  rules: CoverageRule[];
}

export interface RunMetrics {
  taxonomy_breakdown?: Record<string, number>;
  /** `endpoints` is only sent with a single run, not in lists. */
  coverage?: CoverageTotals & { endpoints?: EndpointCoverage[] };
  scope?: { label: string; endpoints: { method: string; path: string }[] };
  used_credential?: boolean;
  skipped_tests?: { test_id_code: string; name: string; reason: string }[];
  skipped_endpoints?: { method: string; path: string; reason: string }[];
  [key: string]: unknown;
}

export interface RunStartPayload {
  /** Leave out to test every endpoint. */
  endpoint_ids?: string[];
  target_base_url: string;
  testing_objective: string;
  categories: string[];
  auth_token_override?: string;
  read_only?: boolean;
}

export interface StartedRun {
  id: string;
  run_uuid: string;
  status: string;
  endpoints: number;
}
