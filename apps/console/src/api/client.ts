import { z } from 'zod'

const configuredApiUrl = import.meta.env.VITE_API_BASE_URL as string | undefined
export const API_BASE_URL = configuredApiUrl === 'same-origin'
  ? window.location.origin
  : configuredApiUrl?.replace(/\/$/, '') || 'http://127.0.0.1:8000'

export class ApiError extends Error {
  status: number
  code: string
  requestId?: string
  retryable: boolean

  constructor(status: number, code: string, message: string, requestId?: string, retryable = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
    this.retryable = retryable
  }
}

export const RunSummarySchema = z.object({
  id: z.string(),
  workspace_id: z.string(),
  project_id: z.string(),
  parent_run_id: z.string().nullable().optional(),
  parent_finding_ids: z.array(z.string()).default([]),
  repository: z.string(),
  pull_request: z.number().nullable().optional(),
  provenance: z.string(),
  run_kind: z.string(),
  phase: z.string(),
  decision: z.string().nullable().optional(),
  decision_label: z.string().nullable().optional(),
  summary: z.string(),
  base_revision: z.string(),
  candidate_revision: z.string(),
  consumer_revisions: z.record(z.string(), z.string()).default({}),
  policy_digest: z.string(),
  fixture_digest: z.string(),
  coverage: z.record(z.string(), z.unknown()).default({}),
  last_event: z.number().default(0),
  elapsed_ms: z.number().default(0),
  model_input_tokens: z.number().default(0),
  model_output_tokens: z.number().default(0),
  model_cost_usd: z.number().default(0),
  report_digest: z.string().nullable().optional(),
  evidence_bundle_digest: z.string().nullable().optional(),
  error_message: z.string().nullable().optional(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
})
export type RunSummary = z.infer<typeof RunSummarySchema>

export interface ApiFinding {
  id: string
  run_id?: string
  repository?: string
  pull_request?: number | null
  provenance?: string
  scenario_id: string
  consumer_id: string
  workflow_id: string
  rule_id: string
  rule_revision: string
  classification: string
  disposition: string
  raw_violation: string
  expected_value: unknown
  baseline_observed_value: unknown
  candidate_observed_value: unknown
  first_divergence: {
    step_index: number
    title: string
    baseline_response: Record<string, unknown>
    candidate_response: Record<string, unknown>
    source_location: string
    code_line: string
  } | null
  explanation: string
  applied_waiver_id?: string | null
  paired_execution_ids?: string[]
  trace_steps_by_execution?: Record<string, Array<{
    index: number
    title: string
    operation: string
    request: Record<string, unknown>
    response: Record<string, unknown>
    source_location: string
    code_line: string
    status_code: number | null
  }>>
  repair_proposals?: Array<{
    id: string
    target_path: string
    unified_diff: string
    before_snippet: string
    after_snippet: string
    explanation: string
    verification_cases: string[]
    model_identifier: string
  }>
  waivers?: Array<{
    id: string
    owner: string
    reason: string
    candidate_digest: string
    expires_at: string
    revoked_at: string | null
  }>
  verification_runs?: Array<{
    verification_run_id: string
    fix_digest: string
    cleared: boolean | null
  }>
}

export interface RunDetail extends RunSummary {
  findings: ApiFinding[]
  evaluations: Array<{
    scenario_id: string
    consumer_id: string
    workflow_id: string
    rule_id: string
    rule_revision: string
    approval_status: string
    mandatory: boolean
    baseline_expected: unknown
    baseline_observed: unknown
    candidate_expected: unknown
    candidate_observed: unknown
    baseline_pass_count: number
    baseline_fail_count: number
    candidate_pass_count: number
    candidate_fail_count: number
    raw_violation: string
    classification: string
    notes: string
  }>
  agents: Array<{
    id: string
    role: string
    step_id: string
    model_identifier: string
    prompt_revision: string
    status: string
    summary: string
    input_tokens: number
    output_tokens: number
    elapsed_ms: number
    cost_usd: number
    evidence_refs: string[]
    created_at: string
  }>
  artifacts: Array<{
    id: string
    storage_key: string
    sha256: string
    size_bytes: number
    redacted: boolean
  }>
  verification_links: Array<{
    parent_run_id: string
    verification_run_id: string
    fix_digest: string
    cleared: boolean | null
    phase?: string
    result: {
      original_case_passed: boolean
      control_case_passed: boolean
      alternate_selection_passed: boolean
      mandatory_suite_passed: boolean
      r3_counts_verified: boolean
      missing_checks: string[]
      cleared: boolean
    } | null
  }>
  report?: Record<string, unknown> | null
}

export interface RunEventItem {
  sequence: number
  time: string
  type: string
  stage: string
  summary: string
  payload: Record<string, unknown>
}

export interface PoliciesPayload {
  items: Array<{
    id: string
    project_id: string
    slug: string
    name: string
    description: string
    current_version: string
    revisions: Array<{
      id: string
      version: string
      status: string
      content_digest: string
      approved_by: string | null
      approved_at: string | null
      rules: Array<{
        id: string
        revision: string
        title: string
        description: string
        evaluator_kind: string
        approval_status: string
        approved_by: string | null
        mandatory: boolean
      }>
    }>
  }>
  waivers: Array<{
    id: string
    finding_id: string
    rule_id: string
    rule_revision: string
    owner: string
    reason: string
    candidate_digest: string
    expires_at: string
    revoked_at: string | null
  }>
  audit_log: Array<{
    id: string
    actor: string
    action: string
    target_type: string
    target_id: string
    created_at: string
  }>
}

export interface HealthStatus {
  status: string
  service: string
  version: string
  execution_mode: string
  connected_mode?: boolean
  demo_mode_enabled?: boolean
  dev_login_enabled?: boolean
  model_adapter: string
  model_available: boolean
  github_app_configured: boolean
  github_oauth_configured?: boolean
}

export interface AuthMe {
  user_id: string
  email: string
  name: string
  role: string
  is_demo_guest: boolean
  workspace: { id: string; slug: string; name: string; is_demo: boolean } | null
}

export interface ProjectSummary {
  id: string
  slug: string
  name: string
  repository: string
  domain: string
  adapter_kind: string
  is_demo: boolean
}

export interface GitHubStatus {
  configured: boolean
  oauth_configured?: boolean
  webhook_secret_configured: boolean
  app_slug: string
  install_url?: string
  setup_status: string
  installations: Array<{
    id?: string
    installation_id: number
    account_login: string
    account_type?: string
    active: boolean
    permissions: Record<string, unknown>
  }>
}

export interface PreflightResult {
  ready: boolean
  mode: string
  source?: string
  repository_full_name?: string
  ref?: string
  workflow_blob_sha?: string | null
  missing_prerequisites: string[]
  warnings: string[]
  config_digest: string | null
}

export interface FixtureSummary {
  id: string
  project_id: string
  slug: string
  version: string
  frozen_clock: string
  random_seed: number
  currency: string
  data: Record<string, unknown>
  content_digest: string
  created_at: string
}

export interface PolicyDiffResponse {
  policy_id: string
  from_rev: string
  to_rev: string
  changes: Array<{
    rule_id: string
    change: 'added' | 'removed' | 'modified'
    before: Record<string, unknown> | null
    after: Record<string, unknown> | null
  }>
}

async function request<T>(path: string, init?: RequestInit, token?: string | null): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init?.headers as Record<string, string> | undefined),
  }
  if (token) headers.Authorization = `Bearer ${token}`
  const resp = await fetch(`${API_BASE_URL}${path}`, { ...init, headers })
  if (!resp.ok) {
    let code = `HTTP_${resp.status}`
    let message = `Request failed (${resp.status}).`
    let requestId: string | undefined
    let retryable = resp.status >= 500 || resp.status === 429
    try {
      const body = await resp.json()
      if (body && typeof body === 'object') {
        if (typeof body.code === 'string') code = body.code
        if (typeof body.message === 'string') message = body.message
        else if (typeof body.detail === 'string') message = body.detail
        if (typeof body.request_id === 'string') requestId = body.request_id
        if (typeof body.retryable === 'boolean') retryable = body.retryable
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, code, message, requestId, retryable)
  }
  return resp.json() as Promise<T>
}

export const api = {
  health: () => request<HealthStatus>('/health'),
  authMe: (token?: string | null) => request<AuthMe>('/v1/auth/me', undefined, token),
  logout: (token?: string | null) => request<{ status: string }>('/v1/auth/logout', { method: 'POST' }, token),
  githubOAuthLoginUrl: (redirectPath = '/') =>
    `${API_BASE_URL}/v1/auth/github/login?redirect_path=${encodeURIComponent(redirectPath)}&format=redirect`,
  listProjects: (token?: string | null) => request<{ items: ProjectSummary[] }>('/v1/projects', undefined, token),
  createRun: (
    body: {
      project_id: string
      base_revision: string
      candidate_revision: string
      pull_request_number?: number | null
      consumer_revisions?: Record<string, string>
      policy_revision?: string
      fixture_revision?: string
    },
    idempotencyKey: string,
    token?: string | null,
  ) =>
    request<{ run_id: string; state: string; status_url: string }>('/v1/runs', {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify(body),
    }, token),
  listRuns: (
    params?: {
      verdict?: string
      repository?: string
      consumer?: string
      pull_request?: string
      started_after?: string
      started_before?: string
      limit?: number
      cursor?: string
    },
    token?: string | null,
  ) => {
    const qs = new URLSearchParams()
    if (params?.verdict) qs.set('verdict', params.verdict)
    if (params?.repository) qs.set('repository', params.repository)
    if (params?.consumer) qs.set('consumer', params.consumer)
    if (params?.pull_request) qs.set('pull_request', params.pull_request)
    if (params?.started_after) qs.set('started_after', params.started_after)
    if (params?.started_before) qs.set('started_before', params.started_before)
    if (params?.limit) qs.set('limit', String(params.limit))
    if (params?.cursor) qs.set('cursor', params.cursor)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<{ items: RunSummary[]; total_count?: number; next_cursor: string | null }>(`/v1/runs${suffix}`, undefined, token)
  },
  getRun: (runId: string, token?: string | null) => request<RunDetail>(`/v1/runs/${encodeURIComponent(runId)}`, undefined, token),
  verifyArtifact: async (runId: string, artifactId: string, token?: string | null) => {
    const headers: Record<string, string> = {}
    if (token) headers.Authorization = `Bearer ${token}`
    const resp = await fetch(
      `${API_BASE_URL}/v1/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(artifactId)}`,
      { headers },
    )
    if (!resp.ok) {
      throw new ApiError(resp.status, `HTTP_${resp.status}`, `Artifact verification failed (${resp.status}).`)
    }
    const buf = await resp.arrayBuffer()
    const hashBuf = await crypto.subtle.digest('SHA-256', buf)
    const computedHex = Array.from(new Uint8Array(hashBuf))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('')
    const headerSha = resp.headers.get('X-Artifact-SHA256') || ''
    const backend = resp.headers.get('X-Artifact-Backend') || 'unknown'
    const redacted = resp.headers.get('X-Artifact-Redacted') === 'true'
    const normalized = headerSha.startsWith('sha256:') ? headerSha : `sha256:${headerSha}`
    const computed = `sha256:${computedHex}`
    return {
      status: resp.status,
      sha256Header: normalized,
      computedSha256: computed,
      backend,
      redacted,
      sizeBytes: buf.byteLength,
      match: normalized === computed,
    }
  },
  getFinding: (findingId: string, token?: string | null) => request<ApiFinding>(`/v1/findings/${encodeURIComponent(findingId)}`, undefined, token),
  startDemo: (
    body: { variant?: 'checkout_a' | 'checkout_a_fixed'; domain?: 'commerce' | 'inventory'; execute_synchronously?: boolean },
    demoSessionId?: string,
  ) =>
    request<{ run_id: string; state: string; status_url: string; decision?: string | null; decision_label?: string | null }>('/v1/demo/start', {
      method: 'POST',
      headers: demoSessionId ? { 'X-Demo-Session': demoSessionId } : undefined,
      body: JSON.stringify(body),
    }),
  resetDemo: (demoSessionId?: string) =>
    request<{ status: string; deleted_runs: number }>('/v1/demo/reset', {
      method: 'POST',
      headers: demoSessionId ? { 'X-Demo-Session': demoSessionId } : undefined,
    }),
  verifyRun: (runId: string, body: { finding_id?: string; fix_digest: string; fix_target?: 'consumer' | 'provider'; checkout_a_variant?: 'checkout_a_fixed' | 'checkout_b' | 'checkout_a' | 'fixed' }, token?: string | null) =>
    request<{ id: string; parent: string; state: string; status_url: string }>(`/v1/runs/${encodeURIComponent(runId)}/verify`, {
      method: 'POST',
      body: JSON.stringify(body),
    }, token),
  cancelRun: (runId: string, reason: string, token?: string | null) =>
    request<{ run_id: string; state: string; reason: string | null }>(`/v1/runs/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }, token),
  replayFinding: (findingId: string, token?: string | null) =>
    request<{ run_id: string; state: string; status_url: string }>(`/v1/findings/${encodeURIComponent(findingId)}/replay`, {
      method: 'POST',
    }, token),
  createWaiver: (findingId: string, body: { owner: string; reason: string; expires_at: string; candidate_digest?: string }, token?: string | null) =>
    request<{ waiver_id: string; raw_violation_preserved: string }>(`/v1/findings/${encodeURIComponent(findingId)}/waivers`, {
      method: 'POST',
      body: JSON.stringify(body),
    }, token),
  revokeWaiver: (waiverId: string, token?: string | null) =>
    request<{ waiver_id: string; revoked_at: string }>(`/v1/waivers/${encodeURIComponent(waiverId)}/revoke`, { method: 'POST' }, token),
  listFixtures: (projectId?: string, token?: string | null) =>
    request<{ items: FixtureSummary[] }>(
      `/v1/fixtures${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`,
      undefined,
      token,
    ),
  registerFixture: (
    body: {
      project_id: string
      slug: string
      version: string
      frozen_clock: string
      random_seed: number
      currency: string
      data: Record<string, unknown>
      expected_digest?: string
    },
    token?: string | null,
  ) =>
    request<{ id: string; project_id: string; slug: string; version: string; content_digest: string; status: string }>(
      '/v1/fixtures',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    ),
  listPolicies: (token?: string | null) => request<PoliciesPayload>('/v1/policies', undefined, token),
  createPolicyDraft: (body: {
    project_id: string
    slug: string
    name: string
    version: string
    description: string
    rules: Array<Record<string, unknown>>
  }, token?: string | null) => request<{ policy_id: string; revision_id: string; version: string; content_digest: string }>('/v1/policies', {
    method: 'POST',
    body: JSON.stringify(body),
  }, token),
  updatePolicyDraft: (revisionId: string, body: { description?: string; rules: Array<Record<string, unknown>> }, token?: string | null) =>
    request<{ revision_id: string; version: string; status: string; content_digest: string }>(`/v1/policies/revisions/${encodeURIComponent(revisionId)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }, token),
  diffPolicyRevisions: (policyId: string, fromRev: string, toRev: string, token?: string | null) =>
    request<PolicyDiffResponse>(`/v1/policies/${encodeURIComponent(policyId)}/diff?from_rev=${encodeURIComponent(fromRev)}&to_rev=${encodeURIComponent(toRev)}`, undefined, token),
  approvePolicy: (policyId: string, approvedBy?: string, token?: string | null) =>
    request<{ policy_id: string; revision_id: string; status: string; approved_by?: string }>(`/v1/policies/${encodeURIComponent(policyId)}/approve`, {
      method: 'POST',
      body: JSON.stringify(approvedBy ? { approved_by: approvedBy } : {}),
    }, token),
  githubStatus: (token?: string | null) => request<GitHubStatus>('/v1/integrations/github', undefined, token),
  linkInstallation: (body: { installation_id: number; account_login: string; account_type?: 'Organization' | 'User' }, token?: string | null) =>
    request<{ id: string; installation_id: number; account_login: string; active: boolean }>('/v1/integrations/github/installations', {
      method: 'POST',
      body: JSON.stringify(body),
    }, token),
  listAvailableRepos: (installationId: number, token?: string | null) =>
    request<{ items: Array<{ github_repo_id: number; full_name: string; default_branch: string; private: boolean }> }>(
      `/v1/integrations/github/installations/${installationId}/available-repositories`,
      undefined,
      token,
    ),
  registerRepository: (
    body: {
      installation_id: number
      full_name: string
      mode?: 'reporting' | 'enforcement'
      trusted_workflow_path?: string
      trusted_workflow_sha?: string | null
    },
    token?: string | null,
  ) =>
    request<{ repository_id: string; github_repo_id: number | null; full_name: string; project_id: string; project_slug: string }>(
      '/v1/integrations/github/repositories',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    ),
  githubPreflight: (body: { repository_full_name: string; config_yaml?: string; has_oidc_workflow_pin?: boolean; ref?: string }, token?: string | null) =>
    request<PreflightResult>('/v1/integrations/github/preflight', {
      method: 'POST',
      body: JSON.stringify(body),
    }, token),
}

export function formatMoneyValue(value: unknown): string {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    if ('amount_minor' in value && 'currency' in value) {
      const rec = value as { amount_minor: number; currency: string }
      const major = rec.amount_minor / 100
      const sym = rec.currency === 'INR' ? '₹' : `${rec.currency} `
      return Number.isInteger(major) ? `${sym}${major.toLocaleString('en-IN')}` : `${sym}${major.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    }
    if ('value' in value && 'unit' in value) {
      const rec = value as { value: unknown; unit: unknown }
      const num = typeof rec.value === 'number' ? rec.value.toLocaleString('en-IN') : String(rec.value)
      return `${num} ${String(rec.unit)}`
    }
    const entries = Object.entries(value as Record<string, unknown>)
    if (entries.length > 0 && entries.every(([, v]) => typeof v === 'number')) {
      return entries.map(([k, v]) => `${k.replace('_count', '')}=${String(v)}`).join(', ')
    }
  }
  if (typeof value === 'string') return value
  if (typeof value === 'number') return String(value)
  if (value === null || value === undefined) return '—'
  return JSON.stringify(value)
}

export function formatProvenance(prov?: string | null): string {
  if (prov === 'connected_pull_request') return 'Connected GitHub PR'
  if (prov === 'controlled_execution') return 'Controlled execution'
  if (prov === 'historical_reproduction') return 'Historical reproduction'
  return 'Synthetic data'
}
