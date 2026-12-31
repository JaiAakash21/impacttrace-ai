import { useState } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight, CheckCircle2, ExternalLink, FlaskConical, Github, Play, RotateCcw, ShieldAlert,
} from 'lucide-react'
import { api, ApiError, type PreflightResult } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

const SAMPLE_CONFIG_YAML = `version: "1.0.0"
project_id: my-service
providers:
  - id: shipping-api
    owner: platform-team
    actions:
      start: "python -m provider.server"
      health_url: "http://127.0.0.1:8080/health"
      reset_url: "http://127.0.0.1:8080/reset"
consumers:
  - id: checkout-a
    owner: checkout-team
    repository: org/checkout
    workflow_id: wf-checkout
    is_control: false
    actions:
      start: "npm start"
      health_url: "http://127.0.0.1:3000/health"
business_rules: ["R1", "R2", "R3"]
required_scenarios:
  - id: checkout-standard
    consumer_id: checkout-a
    action_id: checkout.submit
authorized_owners: ["platform-team"]
trusted_workflow:
  path: .github/workflows/impacttrace-verify.yml
  ref: refs/heads/main
`

export function StartPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const demoSessionId = useUiStore((s) => s.demoSessionId)
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [showDryRunYaml, setShowDryRunYaml] = useState(false)
  const [installIdInput, setInstallIdInput] = useState('')
  const [accountLogin, setAccountLogin] = useState('')
  const [selectedInstallId, setSelectedInstallId] = useState<number | null>(null)
  const [repoName, setRepoName] = useState('')
  const [workflowSha, setWorkflowSha] = useState('')
  const [workflowPath, setWorkflowPath] = useState('.github/workflows/impacttrace-replay.yml')
  const [configYaml, setConfigYaml] = useState(SAMPLE_CONFIG_YAML)
  const [preflight, setPreflight] = useState<PreflightResult | null>(null)
  const [registeredProjectSlug, setRegisteredProjectSlug] = useState('')
  const [baseSha, setBaseSha] = useState('')
  const [headSha, setHeadSha] = useState('')
  const [prNumber, setPrNumber] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const health = useQuery({ queryKey: ['health'], queryFn: api.health, retry: 1 })
  const me = useQuery({
    queryKey: ['auth-me', authToken],
    queryFn: () => api.authMe(authToken),
    enabled: Boolean(authToken),
    retry: 0,
  })
  const connectedAuthRequired = Boolean(health.data?.connected_mode && !authToken)
  const ghStatus = useQuery({
    queryKey: ['github-status', authToken],
    queryFn: () => api.githubStatus(authToken),
    enabled: !connectedAuthRequired,
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })
  const recentRuns = useQuery({
    queryKey: ['runs', 'recent', authToken],
    queryFn: () => api.listRuns({ limit: 5 }, authToken),
    enabled: !connectedAuthRequired,
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })

  const activeInstId = selectedInstallId ?? ghStatus.data?.installations.find((i) => i.active)?.installation_id ?? null
  const availRepos = useQuery({
    queryKey: ['github-avail-repos', activeInstId, authToken],
    queryFn: () => api.listAvailableRepos(activeInstId!, authToken),
    enabled: Boolean(showOnboarding && activeInstId && ghStatus.data?.configured),
    retry: 0,
  })

  const demoAllowed = health.data?.demo_mode_enabled !== false

  const startDemoMut = useMutation({
    mutationFn: (domain: 'commerce' | 'inventory') =>
      api.startDemo({ domain, variant: 'checkout_a', execute_synchronously: false }, demoSessionId),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.run_id}/live`)
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Failed to queue demo execution.'),
  })

  const resetDemoMut = useMutation({
    mutationFn: () => api.resetDemo(demoSessionId),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Your isolated demo session reset (${res.deleted_runs} run(s) cleared). Other sessions and connected repositories are unaffected.`)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Could not reset demo session.'),
  })

  const linkInstMut = useMutation({
    mutationFn: () => {
      const parsedId = Number(installIdInput.trim())
      if (!Number.isInteger(parsedId) || parsedId <= 0) {
        throw new Error('Enter a valid numeric GitHub installation ID.')
      }
      return api.linkInstallation({ installation_id: parsedId, account_login: accountLogin.trim() }, authToken)
    },
    onSuccess: (res) => {
      setSelectedInstallId(res.installation_id)
      setNotice(`Linked GitHub App installation ${res.installation_id} (${res.account_login}).`)
      setError('')
      qc.invalidateQueries({ queryKey: ['github-status'] })
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Could not link installation.'),
  })

  const preflightMut = useMutation({
    mutationFn: () =>
      api.githubPreflight({
        repository_full_name: repoName.trim(),
        config_yaml: showDryRunYaml ? configYaml : undefined,
        has_oidc_workflow_pin: Boolean(workflowSha.trim()),
      }, authToken),
    onSuccess: (res) => {
      setPreflight(res)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Preflight check failed.'),
  })

  const registerMut = useMutation({
    mutationFn: () => {
      if (!activeInstId) throw new Error('Link a GitHub App installation first.')
      if (!repoName.trim()) throw new Error('Select or enter a repository full name.')
      return api.registerRepository({
        installation_id: activeInstId,
        full_name: repoName.trim(),
        mode: 'reporting',
        trusted_workflow_path: workflowPath.trim(),
        trusted_workflow_sha: workflowSha.trim() || null,
      }, authToken)
    },
    onSuccess: (res) => {
      setRegisteredProjectSlug(res.project_slug)
      setNotice(`Registered ${res.full_name} in reporting mode (project: ${res.project_slug}).`)
      setError('')
      qc.invalidateQueries({ queryKey: ['projects'] })
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Repository registration failed.'),
  })

  const launchConnectedMut = useMutation({
    mutationFn: () => {
      if (!registeredProjectSlug || !baseSha.trim() || !headSha.trim()) {
        throw new Error('Register a project and supply immutable base and head commit SHAs.')
      }
      const idemKey = `ui-${registeredProjectSlug}-${headSha.trim()}-${Date.now()}`
      return api.createRun({
        project_id: registeredProjectSlug,
        base_revision: baseSha.trim(),
        candidate_revision: headSha.trim(),
        pull_request_number: prNumber.trim() ? Number(prNumber.trim()) : null,
      }, idemKey, authToken)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.run_id}/live`)
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Failed to queue connected investigation.'),
  })

  return (
    <main id="main" className="frame it-page">
      <section className="it-start-hero">
        <h1>Find API changes that break business behavior.</h1>
        <p className="it-lead">
          Compare real application outcomes across provider versions before a pull request merges.
        </p>
        <div className="it-start-actions">
          <button
            type="button"
            className="action primary"
            onClick={() => { setShowOnboarding((v) => !v); setError('') }}
          >
            <Github size={17} />
            <span>Connect GitHub repository</span>
          </button>
          {demoAllowed && (
            <>
              <button
                type="button"
                className="action"
                disabled={startDemoMut.isPending}
                onClick={() => { setError(''); setNotice(''); startDemoMut.mutate('commerce') }}
              >
                <Play size={16} />
                <span>{startDemoMut.isPending ? 'Queueing…' : 'Run demo scenario'}</span>
              </button>
              <button
                type="button"
                className="action"
                disabled={resetDemoMut.isPending}
                onClick={() => resetDemoMut.mutate()}
              >
                <RotateCcw size={16} />
                <span>Reset demo</span>
              </button>
            </>
          )}
        </div>
        <p className="it-micro">
          {demoAllowed
            ? 'Demo runs execute real isolated local HTTP services asynchronously and reset only your browser session.'
            : 'Connected mode active: anonymous demo execution and local developer login are disabled.'}
        </p>
        {notice && <p role="status" className="it-banner it-banner-pass">{notice}</p>}
        {error && <p role="alert" className="it-banner it-banner-fail">{error}</p>}
      </section>

      <section className="it-steps-grid" aria-label="How ImpactTrace works">
        <article className="it-card">
          <span className="it-step-num">1</span>
          <h2>Connect your repository</h2>
          <p>Sign in with GitHub, link the App installation, and run live preflight against your base-branch <code>.impacttrace/config.yaml</code>.</p>
        </article>
        <article className="it-card">
          <span className="it-step-num">2</span>
          <h2>Define approved business behavior</h2>
          <p>Pin deterministic rules (R1–R8) and independent price, unit, or ledger references. Humans approve policy changes.</p>
        </article>
        <article className="it-card">
          <span className="it-step-num">3</span>
          <h2>Replay changes and inspect evidence</h2>
          <p>Execute baseline and candidate builds inside disposable runners, verify repeat failures, review diffs, and rerun repairs.</p>
        </article>
      </section>

      {showOnboarding && (
        <section className="it-card it-section" aria-labelledby="onboarding-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="onboarding-title">GitHub Repository Onboarding &amp; Preflight</h2>
            <StatusBadge
              value={(ghStatus.data?.configured ?? health.data?.github_app_configured) ? 'approved' : 'unavailable'}
              labelOverride={(ghStatus.data?.configured ?? health.data?.github_app_configured) ? 'App configured' : 'Awaiting GitHub App credentials'}
            />
          </div>
          <p className="it-sub">
            User OAuth identity is separate from App installation access. Untrusted PR builds run in a secretless Actions job; only a separate trusted job holds OIDC identity to hand off sanitized observations.
          </p>

          <div className="flex flex-wrap gap-2 mt-4">
            {(ghStatus.data?.oauth_configured ?? health.data?.github_oauth_configured) ? (
              <a href={api.githubOAuthLoginUrl('/')} className="action primary">
                <Github size={16} />
                <span>{me.data && !me.data.is_demo_guest ? `Signed in as ${me.data.name}` : 'Sign in with GitHub'}</span>
              </a>
            ) : (
              <button type="button" className="action" disabled>
                <Github size={16} />
                <span>GitHub OAuth unavailable (configure CLIENT_ID/SECRET)</span>
              </button>
            )}
            {ghStatus.data?.install_url && (
              <a href={ghStatus.data.install_url} target="_blank" rel="noreferrer" className="action">
                <span>Install GitHub App</span>
                <ExternalLink size={14} />
              </a>
            )}
          </div>

          <div className="it-form-2 mt-5">
            <label className="it-field">
              <span>Link installation ID</span>
              <input value={installIdInput} onChange={(e) => setInstallIdInput(e.target.value)} placeholder="e.g. 12345678" />
            </label>
            <label className="it-field">
              <span>GitHub account / org login</span>
              <input value={accountLogin} onChange={(e) => setAccountLogin(e.target.value)} placeholder="org-name" />
            </label>
          </div>
          <button
            type="button"
            className="action mt-2"
            disabled={linkInstMut.isPending || !installIdInput.trim() || !accountLogin.trim()}
            onClick={() => linkInstMut.mutate()}
          >
            {linkInstMut.isPending ? 'Linking…' : 'Link installation to workspace'}
          </button>

          <div className="it-form-grid mt-5">
            {availRepos.data && availRepos.data.items.length > 0 ? (
              <label className="it-field">
                <span>Select authorized repository (live from GitHub API)</span>
                <select value={repoName} onChange={(e) => setRepoName(e.target.value)}>
                  <option value="">Choose a repository…</option>
                  {availRepos.data.items.map((r) => (
                    <option key={r.github_repo_id} value={r.full_name}>
                      {r.full_name} ({r.default_branch}{r.private ? ', private' : ''})
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label className="it-field">
                <span>Repository full name</span>
                <input value={repoName} onChange={(e) => setRepoName(e.target.value)} placeholder="owner/repo" />
              </label>
            )}
            <label className="it-field">
              <span>Trusted reusable workflow path</span>
              <input value={workflowPath} onChange={(e) => setWorkflowPath(e.target.value)} className="font-mono text-xs" />
            </label>
            <label className="it-field">
              <span>Pinned trusted workflow commit SHA (optional for reporting)</span>
              <input value={workflowSha} onChange={(e) => setWorkflowSha(e.target.value)} className="font-mono text-xs" placeholder="40-char commit SHA" />
            </label>
          </div>

          <label className="inline-flex items-center gap-2 mt-3 text-sm text-secondary">
            <input type="checkbox" checked={showDryRunYaml} onChange={(e) => setShowDryRunYaml(e.target.checked)} />
            <span>Override with pasted YAML for offline dry-run validation (default reads from GitHub API)</span>
          </label>
          {showDryRunYaml && (
            <label className="it-field mt-2">
              <span>Dry-run <code>.impacttrace/config.yaml</code></span>
              <textarea
                rows={9}
                className="font-mono text-xs"
                value={configYaml}
                onChange={(e) => setConfigYaml(e.target.value)}
              />
            </label>
          )}

          <div className="flex flex-wrap gap-2 mt-4">
            <button
              type="button"
              className="action primary"
              disabled={preflightMut.isPending || !repoName.trim()}
              onClick={() => preflightMut.mutate()}
            >
              {preflightMut.isPending ? 'Checking…' : 'Run server preflight'}
            </button>
            <button
              type="button"
              className="action"
              disabled={registerMut.isPending || !activeInstId || !repoName.trim()}
              onClick={() => registerMut.mutate()}
            >
              {registerMut.isPending ? 'Registering…' : 'Register repository'}
            </button>
          </div>

          {preflight && (
            <div className="it-preflight mt-4">
              <div className="flex flex-wrap items-center gap-2 font-semibold">
                {preflight.ready
                  ? <><CheckCircle2 size={18} className="text-pass" /><span>Preflight ready ({preflight.mode} mode)</span></>
                  : <><ShieldAlert size={18} className="text-warn" /><span>Missing prerequisites ({preflight.mode} mode)</span></>}
                <span className="text-xs font-mono text-secondary">
                  Source: {preflight.source === 'github_api' ? 'GitHub API' : 'Offline pasted dry-run'}
                </span>
              </div>
              {preflight.workflow_blob_sha && (
                <p className="text-xs font-mono text-secondary mt-1">Workflow SHA: {preflight.workflow_blob_sha}</p>
              )}
              {preflight.missing_prerequisites.length > 0 && (
                <ul className="it-list mt-2">
                  {preflight.missing_prerequisites.map((m) => <li key={m}>{m}</li>)}
                </ul>
              )}
              {preflight.warnings.length > 0 && (
                <ul className="it-list mt-2 text-secondary">
                  {preflight.warnings.map((w) => <li key={w}>Warning: {w}</li>)}
                </ul>
              )}
            </div>
          )}

          {registeredProjectSlug && (
            <div className="it-preflight mt-4">
              <h3 className="font-semibold text-sm mb-2">Launch connected PR investigation ({registeredProjectSlug})</h3>
              <div className="it-form-2">
                <label className="it-field">
                  <span>Base commit SHA</span>
                  <input value={baseSha} onChange={(e) => setBaseSha(e.target.value)} className="font-mono text-xs" placeholder="base SHA" />
                </label>
                <label className="it-field">
                  <span>Head commit SHA</span>
                  <input value={headSha} onChange={(e) => setHeadSha(e.target.value)} className="font-mono text-xs" placeholder="PR head SHA" />
                </label>
                <label className="it-field">
                  <span>Pull request # (optional)</span>
                  <input value={prNumber} onChange={(e) => setPrNumber(e.target.value)} placeholder="42" />
                </label>
              </div>
              <button
                type="button"
                className="action primary mt-3"
                disabled={launchConnectedMut.isPending}
                onClick={() => launchConnectedMut.mutate()}
              >
                Queue connected investigation
              </button>
            </div>
          )}
        </section>
      )}

      {demoAllowed && (
        <section className="it-card it-section" aria-labelledby="demo-domains-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 id="demo-domains-title">Controlled Executable Demonstrations</h2>
              <p className="it-sub">Separate from connected repositories. Jobs execute asynchronously and stream progress live.</p>
            </div>
            <span className="demo inline-flex items-center gap-1.5"><FlaskConical size={14} />Controlled execution</span>
          </div>
          <div className="it-domain-row">
            <div className="it-domain-box">
              <h3>Commerce shipping default (R1–R3)</h3>
              <p>Silent default flip from standard (₹1,050) to express (₹1,150), control Checkout B, baseline fault, and retry ledger counts.</p>
              <button type="button" className="action" disabled={startDemoMut.isPending} onClick={() => startDemoMut.mutate('commerce')}>
                <span>Run commerce proof</span><ArrowRight size={15} />
              </button>
            </div>
            <div className="it-domain-box">
              <h3>Warehouse inventory &amp; pagination (R4, R6–R8)</h3>
              <p>Second domain proving zero commerce hardcoding: kg-to-g unit bug, duplicate pagination ID, unmapped state, and missing effect.</p>
              <button type="button" className="action" disabled={startDemoMut.isPending} onClick={() => startDemoMut.mutate('inventory')}>
                <span>Run inventory proof</span><ArrowRight size={15} />
              </button>
            </div>
          </div>
        </section>
      )}

      <section className="it-section" aria-labelledby="recent-title">
        <div className="flex items-center justify-between mb-3">
          <h2 id="recent-title">Recent runs</h2>
          <Link to="/runs" className="text-primary font-semibold text-sm">View all runs</Link>
        </div>
        {connectedAuthRequired || (recentRuns.error instanceof ApiError && recentRuns.error.status === 401) ? (
          <div className="it-card flex flex-wrap items-center justify-between gap-3">
            <span className="it-sub">Sign in with GitHub to inspect your workspace runs and approvals.</span>
            {health.data?.github_oauth_configured && (
              <a href={api.githubOAuthLoginUrl('/')} className="action primary">
                <Github size={16} />
                <span>Sign in with GitHub</span>
              </a>
            )}
          </div>
        ) : recentRuns.isLoading ? (
          <div className="it-card it-sub">Loading recent runs…</div>
        ) : recentRuns.isError ? (
          <div className="it-banner it-banner-fail">Could not load runs from the API. Verify the service is reachable.</div>
        ) : null}
        {recentRuns.data && recentRuns.data.items.length === 0 && (
          <div className="it-card it-sub">
            No executed runs yet. Start a run above or open <Link to="/finding-preview" className="text-primary underline">Sample Finding</Link>.
          </div>
        )}
        {recentRuns.data && recentRuns.data.items.length > 0 && (
          <div className="it-list-card">
            {recentRuns.data.items.map((r) => (
              <div key={r.id} className="it-run-row">
                <StatusBadge value={r.decision || r.phase} labelOverride={r.decision_label || undefined} />
                <div className="min-w-0 flex-1">
                  <div className="font-semibold text-ink truncate">{r.repository}{r.pull_request ? ` · PR #${r.pull_request}` : ''}</div>
                  <div className="text-secondary text-xs truncate">{r.summary || `Phase: ${r.phase}`}</div>
                </div>
                <div className="flex gap-2">
                  <Link to={`/runs/${r.id}/live`} className="it-link-btn">Live</Link>
                  <Link to={`/runs/${r.id}`} className="it-link-btn primary-link">Finding</Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  )
}
