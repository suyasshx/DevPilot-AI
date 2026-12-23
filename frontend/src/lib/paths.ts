/** Every screen has a URL, so any run or failing test can be linked to directly. */
export const paths = {
  home: () => '/',
  signIn: () => '/signin',
  register: () => '/register',
  forgot: () => '/forgot-password',
  project: (slug: string) => `/p/${encodeURIComponent(slug)}`,
  overview: (slug: string) => `/p/${encodeURIComponent(slug)}/overview`,
  endpoints: (slug: string) => `/p/${encodeURIComponent(slug)}/endpoints`,
  knowledge: (slug: string) => `/p/${encodeURIComponent(slug)}/knowledge`,
  runAgent: (slug: string, endpointId?: string) =>
    `/p/${encodeURIComponent(slug)}/run${endpointId ? `?endpoint=${encodeURIComponent(endpointId)}` : ''}`,
  runWholeApi: (slug: string) => `/p/${encodeURIComponent(slug)}/run?scope=all`,
  runs: (slug: string) => `/p/${encodeURIComponent(slug)}/runs`,
  run: (slug: string, runId: string) => `/p/${encodeURIComponent(slug)}/runs/${encodeURIComponent(runId)}`,
  test: (slug: string, runId: string, testCode: string) =>
    `/p/${encodeURIComponent(slug)}/runs/${encodeURIComponent(runId)}/${encodeURIComponent(testCode)}`,
};
