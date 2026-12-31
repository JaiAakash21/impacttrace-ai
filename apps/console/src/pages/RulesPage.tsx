import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Edit3, GitCompare, Plus, ShieldCheck } from 'lucide-react'
import { api, ApiError, type PolicyDiffResponse } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

export function RulesPage() {
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const [selectedProjectSlug, setSelectedProjectSlug] = useState('')
  const [showDraft, setShowDraft] = useState(false)
  const [showImportPolicy, setShowImportPolicy] = useState(false)
  const [importPolicyJson, setImportPolicyJson] = useState('')
  const [showRegisterFixture, setShowRegisterFixture] = useState(false)
  const [importFixtureJson, setImportFixtureJson] = useState('')
  const [editingRevId, setEditingRevId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editDesc, setEditDesc] = useState('')
  const [editRuleMeta, setEditRuleMeta] = useState<Record<string, unknown> | null>(null)
  const [draftTitle, setDraftTitle] = useState('')
  const [draftDesc, setDraftDesc] = useState('')
  const [draftVersion, setDraftVersion] = useState('1.1.0')
  const [draftRuleId, setDraftRuleId] = useState('R4')
  const [draftOp, setDraftOp] = useState('unit_conversion')
  const [approver, setApprover] = useState('')
  const [diffResult, setDiffResult] = useState<PolicyDiffResponse | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const healthQ = useQuery({ queryKey: ['health'], queryFn: api.health, retry: 1 })
  const connectedAuthRequired = Boolean(healthQ.data?.connected_mode && !authToken)
  const projectsQ = useQuery({
    queryKey: ['projects', authToken],
    queryFn: () => api.listProjects(authToken),
    enabled: !connectedAuthRequired,
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })
  const meQ = useQuery({
    queryKey: ['auth-me', authToken],
    queryFn: () => api.authMe(authToken),
    enabled: Boolean(authToken),
    retry: 0,
  })
  const polQ = useQuery({
    queryKey: ['policies', authToken],
    queryFn: () => api.listPolicies(authToken),
    enabled: !connectedAuthRequired,
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })

  const projects = projectsQ.data?.items ?? []
  const activeProject = projects.find((p) => p.slug === selectedProjectSlug) ?? projects[0]
  const fixQ = useQuery({
    queryKey: ['fixtures', activeProject?.slug, authToken],
    queryFn: () => api.listFixtures(activeProject?.slug, authToken),
    enabled: !connectedAuthRequired && Boolean(activeProject?.slug),
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })
  const visiblePolicies = (polQ.data?.items ?? []).filter(
    (pol) => !activeProject || pol.project_id === activeProject.id,
  )

  const draftMut = useMutation({
    mutationFn: () => {
      if (!activeProject) throw new Error('Select a project first.')
      return api.createPolicyDraft({
        project_id: activeProject.slug,
        slug: `${activeProject.slug}-rules`,
        name: `${activeProject.name} Rules`,
        version: draftVersion.trim(),
        description: `Draft policy revision for ${activeProject.name}.`,
        rules: [
          {
            id: draftRuleId.trim(),
            revision: draftVersion.trim(),
            title: draftTitle.trim(),
            description: draftDesc.trim(),
            evaluator_kind: draftOp,
            approval_status: 'inferred',
            mandatory: true,
          },
        ],
      }, authToken)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Draft revision v${res.version} saved (${res.content_digest.slice(0, 19)}…).`)
      setDraftTitle('')
      setDraftDesc('')
      setShowDraft(false)
      setError('')
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Failed to create draft rule.'),
  })

  const editDraftMut = useMutation({
    mutationFn: () => {
      if (!editingRevId || !editRuleMeta) throw new Error('No draft rule selected.')
      return api.updatePolicyDraft(editingRevId, {
        rules: [
          {
            ...editRuleMeta,
            title: editTitle.trim(),
            description: editDesc.trim(),
          },
        ],
      }, authToken)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setEditingRevId(null)
      setEditRuleMeta(null)
      setNotice(`Draft revision v${res.version} updated (${res.content_digest.slice(0, 19)}…).`)
      setError('')
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Failed to update draft.'),
  })

  const approveMut = useMutation({
    mutationFn: (revId: string) =>
      api.approvePolicy(revId, meQ.data && !meQ.data.is_demo_guest ? undefined : (approver.trim() || 'Maintainer'), authToken),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Policy revision approved and frozen${res.approved_by ? ` by ${res.approved_by}` : ''}.`)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Approval denied.'),
  })

  const diffMut = useMutation({
    mutationFn: ({ polId, fromRev, toRev }: { polId: string; fromRev: string; toRev: string }) =>
      api.diffPolicyRevisions(polId, fromRev, toRev, authToken),
    onSuccess: (res) => {
      setDiffResult(res)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Could not compare revisions.'),
  })

  const importPolicyMut = useMutation({
    mutationFn: () => {
      if (!activeProject) throw new Error('Select a project first.')
      const parsed = JSON.parse(importPolicyJson) as Record<string, unknown>
      const rules = Array.isArray(parsed.rules) ? parsed.rules as Array<Record<string, unknown>> : null
      if (!rules || rules.length === 0) throw new Error('Policy JSON must include a non-empty rules array.')
      return api.createPolicyDraft({
        project_id: activeProject.slug,
        slug: typeof parsed.slug === 'string' ? parsed.slug : (typeof parsed.id === 'string' ? parsed.id : `${activeProject.slug}-rules`),
        name: typeof parsed.name === 'string' ? parsed.name : `${activeProject.name} Policy`,
        version: typeof parsed.version === 'string' ? parsed.version : '1.0.0',
        description: typeof parsed.description === 'string' ? parsed.description : '',
        rules,
      }, authToken)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Imported draft policy v${res.version} (digest: ${res.content_digest}). Review and approve below.`)
      setShowImportPolicy(false)
      setImportPolicyJson('')
      setError('')
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Failed to import policy JSON.'),
  })

  const registerFixtureMut = useMutation({
    mutationFn: () => {
      if (!activeProject) throw new Error('Select a project first.')
      const parsed = JSON.parse(importFixtureJson) as Record<string, unknown>
      const slug = typeof parsed.slug === 'string' ? parsed.slug : (typeof parsed.id === 'string' ? parsed.id : '')
      if (!slug || typeof parsed.version !== 'string' || typeof parsed.frozen_clock !== 'string' || typeof parsed.random_seed !== 'number' || typeof parsed.currency !== 'string' || !parsed.data || typeof parsed.data !== 'object') {
        throw new Error('Fixture JSON requires slug (or id), version, frozen_clock, random_seed, currency, and data.')
      }
      return api.registerFixture({
        project_id: activeProject.slug,
        slug,
        version: parsed.version,
        frozen_clock: parsed.frozen_clock,
        random_seed: parsed.random_seed,
        currency: parsed.currency,
        data: parsed.data as Record<string, unknown>,
        expected_digest: typeof parsed.expected_digest === 'string' ? parsed.expected_digest : undefined,
      }, authToken)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['fixtures'] })
      setNotice(`Fixture ${res.slug} v${res.version} ${res.status} (digest: ${res.content_digest}).`)
      setShowRegisterFixture(false)
      setImportFixtureJson('')
      setError('')
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Failed to register fixture JSON.'),
  })

  const revokeMut = useMutation({
    mutationFn: (waiverId: string) => api.revokeWaiver(waiverId, authToken),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice('Waiver revoked. Unwaived regressions will block again.')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Could not revoke waiver.'),
  })

  function submitDraft(e: FormEvent) {
    e.preventDefault()
    if (!draftTitle.trim() || !draftDesc.trim()) {
      setError('Enter both a title and plain-language description for the draft rule.')
      return
    }
    draftMut.mutate()
  }

  return (
    <main id="main" className="frame it-page">
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div>
          <h1 className="it-h1">Business rules</h1>
          <p className="it-sub">Approved revisions are immutable. AI can suggest expectations, but only authorized humans approve rules.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {projects.length > 0 && (
            <label className="inline-flex items-center gap-2 text-xs text-secondary">
              <span>Project</span>
              <select
                className="it-inline-input"
                value={activeProject?.slug || ''}
                onChange={(e) => { setSelectedProjectSlug(e.target.value); setDiffResult(null) }}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.slug}>{p.name} ({p.slug})</option>
                ))}
              </select>
            </label>
          )}
          <button type="button" className="action" disabled={!activeProject} onClick={() => { setShowImportPolicy((v) => !v); setShowDraft(false) }}>
            Import policy JSON
          </button>
          <button type="button" className="action primary" disabled={!activeProject} onClick={() => { setShowDraft((v) => !v); setShowImportPolicy(false) }}>
            <Plus size={16} /> Create draft rule
          </button>
        </div>
      </div>

      {notice && <div role="status" className="it-banner it-banner-pass mb-4">{notice}</div>}
      {error && <div role="alert" className="it-banner it-banner-fail mb-4">{error}</div>}

      {showImportPolicy && activeProject && (
        <section className="it-card mb-6" aria-label="Import policy JSON">
          <h2 className="mb-2">Import draft policy JSON for {activeProject.name}</h2>
          <p className="it-sub mb-3">Creates an unapproved draft revision preserving exact rule configs and SHA-256 digest. Approve it explicitly afterward.</p>
          <label className="it-field">
            <span>Policy JSON payload</span>
            <textarea
              rows={10}
              className="font-mono text-xs"
              value={importPolicyJson}
              onChange={(e) => setImportPolicyJson(e.target.value)}
              placeholder='{"slug":"policy-commerce-v1","name":"Commerce Rules v1","version":"1.0.0","rules":[...]}'
            />
          </label>
          <div className="mt-3 flex gap-2">
            <button type="button" className="action primary" disabled={importPolicyMut.isPending || !importPolicyJson.trim()} onClick={() => importPolicyMut.mutate()}>
              {importPolicyMut.isPending ? 'Importing…' : 'Save draft policy'}
            </button>
            <button type="button" className="action" onClick={() => setShowImportPolicy(false)}>Cancel</button>
          </div>
        </section>
      )}

      {showDraft && activeProject && (
        <form onSubmit={submitDraft} className="it-card mb-6">
          <h2 className="mb-3">New draft policy revision for {activeProject.name}</h2>
          <div className="it-form-2">
            <label className="it-field">
              <span>Rule ID</span>
              <input value={draftRuleId} onChange={(e) => setDraftRuleId(e.target.value)} />
            </label>
            <label className="it-field">
              <span>Policy version</span>
              <input value={draftVersion} onChange={(e) => setDraftVersion(e.target.value)} />
            </label>
            <label className="it-field">
              <span>Operator</span>
              <select value={draftOp} onChange={(e) => setDraftOp(e.target.value)}>
                <option value="field_equals">R1 · field_equals</option>
                <option value="reference_sum">R2 · reference_sum</option>
                <option value="effect_counts">R3 · effect_counts</option>
                <option value="unit_conversion">R4 · unit_conversion</option>
                <option value="half_up_rounding">R5 · half_up_rounding</option>
                <option value="ordered_unique_ids">R6 · ordered_unique_ids</option>
                <option value="state_action_matrix">R7 · state_action_matrix</option>
                <option value="downstream_effects_once">R8 · downstream_effects_once</option>
              </select>
            </label>
            <label className="it-field">
              <span>Plain-language title</span>
              <input value={draftTitle} onChange={(e) => setDraftTitle(e.target.value)} placeholder="Convert weight to grams" />
            </label>
          </div>
          <label className="it-field mt-3">
            <span>Rule description</span>
            <textarea rows={2} value={draftDesc} onChange={(e) => setDraftDesc(e.target.value)} placeholder="Explain the approved customer outcome clearly." />
          </label>
          <div className="mt-3 flex gap-2">
            <button type="submit" className="action primary" disabled={draftMut.isPending}>Save draft</button>
            <button type="button" className="action" onClick={() => setShowDraft(false)}>Cancel</button>
          </div>
        </form>
      )}

      {diffResult && (
        <section className="it-card mb-5">
          <div className="flex items-center justify-between gap-2 mb-2">
            <h2>Revision diff: v{diffResult.from_rev} → v{diffResult.to_rev}</h2>
            <button type="button" className="it-link-btn" onClick={() => setDiffResult(null)}>Close diff</button>
          </div>
          {diffResult.changes.length === 0 ? (
            <p className="it-sub">No rule differences between these revisions.</p>
          ) : (
            <ul className="it-rule-list">
              {diffResult.changes.map((c) => (
                <li key={c.rule_id}>
                  <strong>{c.rule_id} · {c.change}</strong>
                  <pre className="text-xs mt-1 overflow-x-auto">{JSON.stringify({ before: c.before, after: c.after }, null, 2)}</pre>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {connectedAuthRequired || (polQ.error instanceof ApiError && polQ.error.status === 401) ? (
        <div className="it-card flex flex-wrap items-center justify-between gap-3">
          <span className="it-sub">Sign in with GitHub to inspect and approve business rules and reference fixtures.</span>
          {healthQ.data?.github_oauth_configured && (
            <a href={api.githubOAuthLoginUrl('/rules')} className="action primary">Sign in with GitHub</a>
          )}
        </div>
      ) : polQ.isLoading ? (
        <div className="it-card it-sub">Loading rules…</div>
      ) : polQ.isError ? (
        <div className="it-banner it-banner-fail">Could not load policies from the API.</div>
      ) : null}

      {polQ.data && (
        <>
          {visiblePolicies.length === 0 && (
            <div className="it-card it-sub mb-5">No policy revisions recorded for the selected project yet.</div>
          )}
          {visiblePolicies.map((pol) => (
            <section key={pol.id} className="it-card mb-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div>
                  <h2>{pol.name}</h2>
                  <p className="it-sub">{pol.description || pol.slug} · Active version: v{pol.current_version}</p>
                </div>
                {pol.revisions.length >= 2 && (
                  <button
                    type="button"
                    className="it-link-btn inline-flex items-center gap-1"
                    onClick={() => diffMut.mutate({
                      polId: pol.id,
                      fromRev: pol.revisions[1].version,
                      toRev: pol.revisions[0].version,
                    })}
                  >
                    <GitCompare size={14} /> Compare v{pol.revisions[1].version} → v{pol.revisions[0].version}
                  </button>
                )}
              </div>
              {pol.revisions.map((rev) => (
                <div key={rev.id} className="it-rev-block">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <ShieldCheck size={16} className="text-pass" />
                      <strong className="font-mono text-sm">v{rev.version}</strong>
                      <StatusBadge value={rev.status} />
                      <span className="font-mono text-xs text-secondary break-all">{rev.content_digest}</span>
                    </div>
                    {rev.status === 'draft' ? (
                      <div className="flex flex-wrap items-center gap-2">
                        {meQ.data && !meQ.data.is_demo_guest ? (
                          <span className="text-xs text-secondary">Approver: {meQ.data.email}</span>
                        ) : (
                          <input
                            aria-label="Approver name"
                            className="it-inline-input"
                            value={approver}
                            onChange={(e) => setApprover(e.target.value)}
                            placeholder="Approver name"
                          />
                        )}
                        <button type="button" className="action primary" disabled={approveMut.isPending} onClick={() => approveMut.mutate(rev.id)}>
                          <CheckCircle2 size={15} /> Approve revision
                        </button>
                      </div>
                    ) : (
                      <span className="text-xs text-secondary">Approved by {rev.approved_by || 'Maintainer'}</span>
                    )}
                  </div>
                  <ul className="it-rule-list">
                    {rev.rules.map((rule) => (
                      <li key={rule.id}>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span><strong>{rule.id}</strong> {rule.title}</span>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs text-secondary">{rule.evaluator_kind}</span>
                            {rev.status === 'draft' && (
                              <button
                                type="button"
                                className="it-link-btn inline-flex items-center gap-1"
                                onClick={() => {
                                  setEditingRevId(rev.id)
                                  setEditTitle(rule.title)
                                  setEditDesc(rule.description)
                                  setEditRuleMeta(rule as unknown as Record<string, unknown>)
                                }}
                              >
                                <Edit3 size={12} /> Edit draft
                              </button>
                            )}
                          </div>
                        </div>
                        <p className="text-xs text-secondary mt-1">{rule.description}</p>
                        {editingRevId === rev.id && editRuleMeta?.id === rule.id && (
                          <div className="mt-3 p-3 border border-line rounded-lg bg-surface space-y-2">
                            <input className="it-inline-input w-full" value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
                            <textarea rows={2} className="it-inline-input w-full" value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
                            <div className="flex gap-2">
                              <button type="button" className="action primary" disabled={editDraftMut.isPending} onClick={() => editDraftMut.mutate()}>Save changes</button>
                              <button type="button" className="action" onClick={() => { setEditingRevId(null); setEditRuleMeta(null) }}>Cancel</button>
                            </div>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </section>
          ))}

          <section className="it-card mt-6">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <h2>Frozen reference fixtures</h2>
              <button type="button" className="action" disabled={!activeProject} onClick={() => setShowRegisterFixture((v) => !v)}>
                <Plus size={15} /> Register fixture JSON
              </button>
            </div>
            {showRegisterFixture && activeProject && (
              <div className="mb-4 p-3 border border-line rounded-lg bg-surface space-y-2">
                <p className="text-xs text-secondary">Paste a frozen fixture JSON payload (optionally with expected_digest to assert an exact SHA-256 match).</p>
                <textarea
                  rows={8}
                  aria-label="Fixture JSON payload"
                  className="font-mono text-xs w-full border border-line rounded p-2"
                  value={importFixtureJson}
                  onChange={(e) => setImportFixtureJson(e.target.value)}
                  placeholder='{"slug":"fixture-cart-v1","version":"1.0.0","frozen_clock":"2026-12-30T00:00:00Z","random_seed":42,"currency":"INR","data":{}}'
                />
                <div className="flex gap-2">
                  <button type="button" className="action primary" disabled={registerFixtureMut.isPending || !importFixtureJson.trim()} onClick={() => registerFixtureMut.mutate()}>
                    {registerFixtureMut.isPending ? 'Registering…' : 'Register frozen fixture'}
                  </button>
                  <button type="button" className="action" onClick={() => setShowRegisterFixture(false)}>Cancel</button>
                </div>
              </div>
            )}
            {!fixQ.data || fixQ.data.items.length === 0 ? (
              <p className="it-sub">No frozen reference fixture registered for the selected project yet.</p>
            ) : (
              <ul className="it-rule-list">
                {fixQ.data.items.map((fx) => (
                  <li key={fx.id}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong>{fx.slug} · v{fx.version}</strong>
                      <span className="font-mono text-xs text-secondary">{fx.currency} · seed {fx.random_seed}</span>
                    </div>
                    <p className="font-mono text-xs text-secondary mt-1 break-all">{fx.content_digest}</p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="it-grid-2 mt-6">
            <div className="it-card">
              <h2 className="mb-3">Scoped waivers</h2>
              {polQ.data.waivers.length === 0 ? (
                <p className="it-sub">No active or historical waivers recorded.</p>
              ) : (
                <ul className="it-rule-list">
                  {polQ.data.waivers.map((w) => {
                    const expired = !w.revoked_at && new Date(w.expires_at).getTime() <= Date.now()
                    return (
                      <li key={w.id}>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <strong>{w.rule_id} · {w.owner}</strong>
                          <StatusBadge
                            value={w.revoked_at ? 'cancelled' : expired ? 'hold' : 'intended_change'}
                            labelOverride={w.revoked_at ? 'Revoked' : expired ? 'Expired' : 'Active waiver'}
                          />
                        </div>
                        <p className="text-xs text-secondary mt-1">{w.reason}</p>
                        <div className="flex flex-wrap items-center justify-between gap-2 mt-2">
                          <span className="font-mono text-xs text-secondary">Expires {w.expires_at.slice(0, 10)} · {w.candidate_digest.slice(0, 14)}…</span>
                          {!w.revoked_at && (
                            <button type="button" className="it-link-btn" onClick={() => revokeMut.mutate(w.id)}>Revoke</button>
                          )}
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>

            <div className="it-card">
              <h2 className="mb-3">Audit history</h2>
              {polQ.data.audit_log.length === 0 ? (
                <p className="it-sub">No audit records yet.</p>
              ) : (
                <ul className="it-audit-list">
                  {polQ.data.audit_log.map((a) => (
                    <li key={a.id}>
                      <div className="font-mono text-xs text-ink">{a.action}</div>
                      <div className="text-xs text-secondary">{a.actor} · {a.target_type} · {a.created_at.slice(0, 19).replace('T', ' ')} UTC</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}
    </main>
  )
}
