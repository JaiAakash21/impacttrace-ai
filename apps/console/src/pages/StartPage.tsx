import { useState } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight, CheckCircle2, FlaskConical, Github, Play, RotateCcw, ShieldAlert,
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
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [repoName, setRepoName] = useState('org/my-service')
  const [configYaml, setConfigYaml] = useState(SAMPLE_CONFIG_YAML)
  const [preflight, setPreflight] = useState<PreflightResult | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const ghStatus = useQuery({
    queryKey: ['github-status'],
    queryFn: () => api.githubStatus(authToken),
    retry: 1,
  })
  const recentRuns = useQuery({
    queryKey: ['runs', 'recent'],
    queryFn: () => api.listRuns({ limit: 5 }, authToken),
    retry: 1,
  })

  const startDemoMut = useMutation({
    mutationFn: (domain: 'commerce' | 'inventory') =>
      api.startDemo({ domain, variant: 'checkout_a', execute_synchronously: true }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.run_id}`)
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Failed to start demo execution.'),
  })

  const resetDemoMut = useMutation({
    mutationFn: api.resetDemo,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Demo workspace reset (${res.deleted_runs} demo run(s) cleared). Connected repositories are unaffected.`)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Could not reset demo workspace.'),
  })

  const preflightMut = useMutation({
    mutationFn: () =>
      api.githubPreflight({
        repository_full_name: repoName.trim(),
        config_yaml: configYaml,
        has_oidc_workflow_pin: false,
      }, authToken),
    onSuccess: (res) => {
      setPreflight(res)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Preflight check failed.'),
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
          <button
            type="button"
            className="action"
            disabled={startDemoMut.isPending}
            onClick={() => { setError(''); setNotice(''); startDemoMut.mutate('commerce') }}
          >
            <Play size={16} />
            <span>{startDemoMut.isPending ? 'Executing replay…' : 'Run demo scenario'}</span>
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
        </div>
        <p className="it-micro">
          Demo runs execute real isolated local HTTP services and SQLite test-mode ledgers. Reset demo clears only the isolated demo workspace.
        </p>
        {notice && <p role="status" className="it-banner it-banner-pass">{notice}</p>}
        {error && <p role="alert" className="it-banner it-banner-fail">{error}</p>}
      </section>

      <section className="it-steps-grid" aria-label="How ImpactTrace works">
        <article className="it-card">
          <span className="it-step-num">1</span>
          <h2>Connect your repository</h2>
          <p>Install the GitHub App with minimum read/check permissions and validate your versioned <code>.impacttrace/config.yaml</code>.</p>
        </article>
        <article className="it-card">
          <span className="it-step-num">2</span>
          <h2>Define approved business behavior</h2>
          <p>Pin deterministic rules (R1–R8) and independent price, unit, or ledger references. Humans approve policy changes.</p>
        </article>
        <article className="it-card">
          <span className="it-step-num">3</span>
          <h2>Replay changes and inspect evidence</h2>
          <p>Execute baseline and candidate builds in isolation, verify repeat failures, review minimal diffs, and rerun repairs.</p>
        </article>
      </section>

      {showOnboarding && (
        <section className="it-card it-section" aria-labelledby="onboarding-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="onboarding-title">GitHub Repository Onboarding &amp; Preflight</h2>
            <StatusBadge
              value={ghStatus.data?.configured ? 'approved' : 'unavailable'}
              labelOverride={ghStatus.data?.configured ? 'App credentials configured' : 'Awaiting GitHub App credentials'}
            />
          </div>
          <p className="it-sub">
            Connected repositories run in disposable GitHub-hosted Linux runners with OIDC authentication and zero App/model keys in PR build jobs.
            Configure <code>GITHUB_APP_ID</code>, <code>GITHUB_PRIVATE_KEY</code>, and <code>GITHUB_WEBHOOK_SECRET</code> to enable live webhook and Check Run publication.
          </p>
          <div className="it-form-grid">
            <label className="it-field">
              <span>Repository full name</span>
              <input value={repoName} onChange={(e) => setRepoName(e.target.value)} placeholder="owner/repo" />
            </label>
            <label className="it-field">
              <span>Validate <code>.impacttrace/config.yaml</code></span>
              <textarea
                rows={10}
                className="font-mono text-xs"
                value={configYaml}
                onChange={(e) => setConfigYaml(e.target.value)}
              />
            </label>
          </div>
          <div className="flex flex-wrap gap-2 mt-4">
            <button
              type="button"
              className="action primary"
              disabled={preflightMut.isPending}
              onClick={() => preflightMut.mutate()}
            >
              {preflightMut.isPending ? 'Checking prerequisites…' : 'Run preflight check'}
            </button>
          </div>
          {preflight && (
            <div className="it-preflight mt-4">
              <div className="flex items-center gap-2 font-semibold">
                {preflight.ready
                  ? <><CheckCircle2 size={18} className="text-pass" /><span>Preflight ready ({preflight.mode} mode)</span></>
                  : <><ShieldAlert size={18} className="text-warn" /><span>Missing prerequisites ({preflight.mode} mode)</span></>}
              </div>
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
        </section>
      )}

      <section className="it-card it-section" aria-labelledby="demo-domains-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 id="demo-domains-title">Controlled Executable Demonstrations</h2>
            <p className="it-sub">Separate from connected repositories. Every run starts fresh isolated HTTP services and SQLite ledgers.</p>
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

      <section className="it-section" aria-labelledby="recent-title">
        <div className="flex items-center justify-between mb-3">
          <h2 id="recent-title">Recent runs</h2>
          <Link to="/runs" className="text-primary font-semibold text-sm">View all runs</Link>
        </div>
        {recentRuns.isLoading && <div className="it-card it-sub">Loading recent runs…</div>}
        {recentRuns.isError && <div className="it-banner it-banner-fail">Could not load runs from API. Verify the backend is running on port 8000.</div>}
        {recentRuns.data && recentRuns.data.items.length === 0 && (
          <div className="it-card it-sub">
            No executed runs yet. Click <strong>Run demo scenario</strong> above or open <Link to="/finding-preview" className="text-primary underline">Sample Finding</Link>.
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
