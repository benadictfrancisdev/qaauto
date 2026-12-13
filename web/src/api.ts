export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  });
  const body = await response.json().catch(() => ({}));
  const detail = typeof body.detail === 'string' ? body.detail : undefined;
  if (!response.ok) throw new Error(body.error || detail || `Request failed (${response.status})`);
  return body as T;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isTestCase(value: unknown): value is TestCase {
  if (!isRecord(value) || !isRecord(value.specification)) return false;
  const specification = value.specification;
  return typeof value.id === 'string'
    && typeof value.applicationId === 'string'
    && typeof value.discoveryId === 'string'
    && Array.isArray(value.sourceEvidence)
    && value.sourceEvidence.every((evidence) => isRecord(evidence)
      && typeof evidence.path === 'string'
      && typeof evidence.title === 'string'
      && typeof evidence.url === 'string')
    && typeof specification.title === 'string'
    && typeof specification.description === 'string'
    && typeof specification.role === 'string'
    && typeof specification.priority === 'string'
    && typeof specification.risk === 'string'
    && Array.isArray(specification.preconditions)
    && specification.preconditions.every((item) => typeof item === 'string')
    && Array.isArray(specification.steps)
    && specification.steps.every((step) => isRecord(step) && typeof step.type === 'string')
    && Array.isArray(specification.expectedOutcomes)
    && specification.expectedOutcomes.every((item) => typeof item === 'string')
    && Array.isArray(specification.tags)
    && specification.tags.every((item) => typeof item === 'string')
    && ['draft', 'approved', 'rejected'].includes(String(value.status))
    && ['gemini', 'rules'].includes(String(value.generatedBy))
    && (value.reviewNotes === undefined
      || (Array.isArray(value.reviewNotes) && value.reviewNotes.every((item) => typeof item === 'string')));
}

export async function generateTestCases(
  applicationId: string,
  discoveryId: string,
  mode: 'auto' | 'rules',
): Promise<TestCase[]> {
  const response = await api<unknown>(`/applications/${applicationId}/generate`, {
    method: 'POST',
    body: JSON.stringify({ discoveryId, mode }),
  });
  if (!Array.isArray(response) || !response.every(isTestCase)) {
    throw new Error('Test generation returned an invalid response. Refresh the discovery and try again.');
  }
  return response;
}

export interface Application {
  id: string;
  name: string;
  baseUrl: string;
  allowedOrigins: string[];
  authLoginOrigins: string[];
  authProfiles: AuthProfile[];
  environment: 'development' | 'staging' | 'production';
  authStatePath?: string;
}
export interface AuthProfile {
  id: string;
  role: string;
  authenticatedPath: string;
  authenticatedText: string;
  status: 'not_connected' | 'starting' | 'waiting_for_user' | 'authenticated' | 'expired' | 'error';
  lastValidatedAt?: string;
  error?: string;
}
export interface AuthSession {
  id: string;
  applicationId: string;
  profileId: string;
  status: 'starting' | 'waiting_for_user' | 'completed' | 'failed' | 'cancelled';
  error?: string | null;
}
export interface TestCase {
  id: string;
  applicationId: string;
  discoveryId: string;
  authProfileId?: string | null;
  sourceEvidence: Array<{ path: string; title: string; url: string; screenshotPath?: string }>;
  specification: {
    title: string; description: string; role: string; priority: string; risk: string;
    preconditions: string[];
    steps: Array<{ type: string; path?: string; contains?: string; text?: string; locator?: { kind: string; value: string }; value?: string; intent?: string }>;
    expectedOutcomes: string[]; tags: string[];
  };
  status: 'draft' | 'approved' | 'rejected';
  generatedBy: 'gemini' | 'rules';
  reviewNotes?: string[];
  approvedBy?: string;
}
export interface Run {
  id: string;
  applicationId: string;
  status: 'queued' | 'running' | 'completed' | 'failed';
  startedAt: string;
  finishedAt?: string;
  summary?: { total: number; passed: number; failed: number; errors: number; blocked: number; inconclusive: number };
  error?: string;
  reportPath?: string;
  results: Array<{ testCaseId: string; authProfileId?: string | null; role?: string | null; title: string; status: string; durationMs: number; error?: string; screenshotPath?: string; tracePath?: string; consoleErrors?: string[]; failedRequests?: string[] }>;
}
export interface Discovery {
  id: string;
  applicationId: string;
  status: 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'auth_required';
  provider: string;
  coverage?: {
    pagesVisited?: number;
    pagesCaptured?: number;
    pageLimit?: number;
    routesDiscovered?: number;
    routesBlocked?: number;
    routesFailed?: number;
    routesSkipped?: number;
    navigationWarnings?: number;
    limitReached?: boolean;
  };
  routeCoverage?: Array<{ url: string; path: string; status: 'captured' | 'failed' | 'skipped' | 'auth_required'; reason?: string | null }>;
  warnings?: string[];
  consoleMessages?: string[];
  networkFailures?: string[];
  pages: Array<{ url: string; path: string; title: string; headings: string[]; visibleText: string; screenshotPath?: string }>;
  error?: string;
}
