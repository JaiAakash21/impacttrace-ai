import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Plus, ShieldCheck } from 'lucide-react'
import { api, ApiError } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

export function RulesPage() {
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const [showDraft, setShowDraft] = useState(false)
  const [draftTitle, setDraftTitle] = useState('')
  const [draftDesc, setDraftDesc] = useState('')
  const [draftVersion, setDraftVersion] = useState('1.1.0')
  const [draftRuleId, setDraftRuleId] = useState('R4')
  const [draftOp, setDraftOp] = useState('unit_conversion')
  const [approver, setApprover] = useState('Platform Maintainer')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const polQ = useQuery({
    queryKey: ['policies'],
    queryFn: () => api.listPolicies(authToken),
  })

  const draftMut = useMutation({
    mutationFn: () =>
      api.createPolicyDraft({
        project_id: 'commerce',
        slug: 'commerce-drafts',
        name: 'Draft Business Rules',
        version: draftVersion.trim(),
        description: 'Human-reviewed draft policy revision.',
        rules: [
          {
            id: draftRuleId,
            revision: draftVersion.trim(),
            title: draftTitle.trim(),
            description: draftDesc.trim(),
            evaluator_kind: draftOp,
            approval_status: 'inferred',
            mandatory: true,
          },
        ],
      }, authToken),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice(`Draft revision v${res.version} saved (${res.content_digest.slice(0, 19)}…).`)
      setDraftTitle('')
      setDraftDesc('')
      setShowDraft(false)
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Failed to create draft rule.'),
  })

  const approveMut = useMutation({
    mutationFn: (revId: string) => api.approvePolicy(revId, approver.trim() || 'Maintainer', authToken),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['policies'] })
      setNotice('Policy revision approved and frozen.')
      setError('')
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Approval denied.'),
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
        <button type="button" className="action primary" onClick={() => setShowDraft((v) => !v)}>
          <Plus size={16} /> Create draft rule
        </button>
      </div>

      {notice && <div role="status" className="it-banner it-banner-pass mb-4">{notice}</div>}
      {error && <div role="alert" className="it-banner it-banner-fail mb-4">{error}</div>}

      {showDraft && (
        <form onSubmit={submitDraft} className="it-card mb-6">
          <h2 className="mb-3">New draft policy revision</h2>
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

      {polQ.isLoading && <div className="it-card it-sub">Loading rules…</div>}
      {polQ.isError && <div className="it-banner it-banner-fail">Could not load policies from the API.</div>}

      {polQ.data && (
        <>
          {polQ.data.items.map((pol) => (
            <section key={pol.id} className="it-card mb-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div>
                  <h2>{pol.name}</h2>
                  <p className="it-sub">{pol.description || pol.slug} · Active version: v{pol.current_version}</p>
                </div>
              </div>
              {pol.revisions.map((rev) => (
                <div key={rev.id} className="it-rev-block">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <ShieldCheck size={16} className="text-pass" />
                      <strong className="font-mono text-sm">v{rev.version}</strong>
                      <StatusBadge value={rev.status} />
                      <span className="font-mono text-xs text-secondary">{rev.content_digest.slice(0, 19)}…</span>
                    </div>
                    {rev.status === 'draft' ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          aria-label="Approver name"
                          className="it-inline-input"
                          value={approver}
                          onChange={(e) => setApprover(e.target.value)}
                          placeholder="Approver name"
                        />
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
                          <span className="font-mono text-xs text-secondary">{rule.evaluator_kind}</span>
                        </div>
                        <p className="text-xs text-secondary mt-1">{rule.description}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </section>
          ))}

          <section className="it-grid-2 mt-6">
            <div className="it-card">
              <h2 className="mb-3">Scoped waivers</h2>
              {polQ.data.waivers.length === 0 ? (
                <p className="it-sub">No active or historical waivers recorded.</p>
              ) : (
                <ul className="it-rule-list">
                  {polQ.data.waivers.map((w) => (
                    <li key={w.id}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <strong>{w.rule_id} · {w.owner}</strong>
                        <StatusBadge value={w.revoked_at ? 'cancelled' : 'intended_change'} labelOverride={w.revoked_at ? 'Revoked' : 'Active waiver'} />
                      </div>
                      <p className="text-xs text-secondary mt-1">{w.reason}</p>
                      <div className="flex flex-wrap items-center justify-between gap-2 mt-2">
                        <span className="font-mono text-xs text-secondary">Expires {w.expires_at.slice(0, 10)} · {w.candidate_digest.slice(0, 14)}…</span>
                        {!w.revoked_at && (
                          <button type="button" className="it-link-btn" onClick={() => revokeMut.mutate(w.id)}>Revoke</button>
                        )}
                      </div>
                    </li>
                  ))}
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
