import { useId, useRef, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight, ChevronDown, CircleAlert, CircleCheck, CircleMinus, CircleX,
  Clock3, Flag, OctagonX, RotateCcw, ShieldCheck, Sparkles, TriangleAlert, X,
} from 'lucide-react'
import { api, ApiError, formatMoneyValue, formatProvenance } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { isValidIsoDate, localDate } from '../finding'

function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const dialog = ref.current!
    const trigger = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog ref={ref} onCancel={close} aria-labelledby={titleId}>
      <div className="flex justify-between items-center gap-2">
        <h2 id={titleId}>{title}</h2>
        <button type="button" aria-label="Close" className="close" onClick={close}><X size={21} /></button>
      </div>
      {children}
    </dialog>
  )
}

export function RunFindingPage() {
  const { runId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const [openStep, setOpenStep] = useState<number | null>(null)
  const [viewByStep, setViewByStep] = useState<Record<number, string>>({})
  const [modal, setModal] = useState<'review' | 'waiver' | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const runQ = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId, authToken),
    refetchInterval: (q) => {
      const p = q.state.data?.phase
      return p && !['complete', 'cancelled', 'superseded', 'system_error'].includes(p) ? 2000 : false
    },
  })

  const run = runQ.data
  const primaryFinding = run?.findings.find((f) => f.classification === 'regression')
    ?? run?.findings.find((f) => f.classification === 'intended_change')
    ?? run?.findings[0]

  const findingDetailQ = useQuery({
    queryKey: ['finding', primaryFinding?.id],
    queryFn: () => api.getFinding(primaryFinding!.id, authToken),
    enabled: Boolean(primaryFinding?.id),
  })

  const verifyMut = useMutation({
    mutationFn: () =>
      api.verifyRun(runId, {
        finding_id: primaryFinding?.id,
        fix_digest: `checkout-a-fixed-${Date.now()}`,
        checkout_a_variant: 'checkout_a_fixed',
      }, authToken),
    onSuccess: (res) => {
      setModal(null)
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.id}/live`)
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Could not launch verification run.'),
  })

  const replayMut = useMutation({
    mutationFn: () => api.replayFinding(primaryFinding!.id, authToken),
    onSuccess: (res) => {
      setNotice(`Replay queued: ${res.run_id}.`)
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.run_id}/live`)
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Replay request failed.'),
  })

  const waiverMut = useMutation({
    mutationFn: (payload: { owner: string; reason: string; expires_at: string }) =>
      api.createWaiver(primaryFinding!.id, payload, authToken),
    onSuccess: () => {
      setModal(null)
      setError('')
      setNotice('Scoped waiver recorded with audit trail. Failed observation remains visible.')
      qc.invalidateQueries({ queryKey: ['run', runId] })
      qc.invalidateQueries({ queryKey: ['finding', primaryFinding?.id] })
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Failed to save waiver.'),
  })

  if (runQ.isLoading) return <main id="main" className="frame py-12" role="status">Loading executed finding…</main>
  if (runQ.isError || !run) {
    return (
      <main id="main" className="frame py-12">
        <div role="alert" className="it-banner it-banner-fail">
          Could not load run <code>{runId}</code>. Verify the backend is running or open <Link to="/finding-preview" className="underline">Sample Finding</Link>.
        </div>
      </main>
    )
  }

  const fd = findingDetailQ.data
  const f = primaryFinding
  const tone = run.decision === 'block' ? 'fail' : run.decision === 'pass' ? 'pass' : 'warn'
  const VerdictIcon = run.decision === 'block' ? OctagonX : run.decision === 'pass' ? CircleCheck : run.decision === 'hold' ? CircleAlert : TriangleAlert

  // Pull paired baseline and candidate trace steps directly from real finding detail!
  const execIds = fd?.paired_execution_ids ?? []
  const baseExecId = execIds.find((id) => id.includes('-baseline-')) ?? execIds[0]
  const candExecId = execIds.find((id) => id.includes('-candidate-')) ?? execIds[2] ?? execIds[1]
  const baseSteps = baseExecId ? (fd?.trace_steps_by_execution?.[baseExecId] ?? []) : []
  const candSteps = candExecId ? (fd?.trace_steps_by_execution?.[candExecId] ?? []) : []
  const firstDiffIdx = f?.first_divergence?.step_index ?? 0
  const effectiveOpen = openStep === null ? (baseSteps.length > 0 ? firstDiffIdx : null) : openStep

  const evalsForTarget = run.evaluations.filter((e) => !f || e.scenario_id === f.scenario_id)
  const controlEval = run.evaluations.find((e) => e.scenario_id.includes('checkout-b') && e.classification === 'pass')
  const baselineFaultEval = run.evaluations.find((e) => e.classification === 'baseline_fault' || e.classification === 'pre_existing')
  const proposal = fd?.repair_proposals?.[0]
  const verifiedLink = run.verification_links.find((v) => v.parent_run_id === run.id)

  function submitWaiver(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const owner = String(form.get('owner') ?? '').trim()
    const reason = String(form.get('reason') ?? '').trim()
    const expires = String(form.get('expires') ?? '').trim()
    if (!owner) { setError('Enter an owner for this waiver.'); return }
    if (!reason) { setError('Enter a reason for this waiver.'); return }
    if (!isValidIsoDate(expires) || expires < localDate()) { setError('Choose today or a future expiry date.'); return }
    waiverMut.mutate({ owner, reason, expires_at: `${expires}T23:59:59Z` })
  }

  return (
    <>
      <main id="main" className="frame">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3 text-xs text-secondary">
          <span className="font-mono">{run.repository}{run.pull_request ? ` · PR #${run.pull_request}` : ''} · {formatProvenance(run.provenance)}</span>
          <div className="flex gap-3">
            <Link to={`/runs/${run.id}/live`} className="text-primary font-semibold">Live timeline</Link>
            {verifiedLink && (
              <Link to={`/runs/${verifiedLink.verification_run_id}/verify`} className="text-primary font-semibold">View fix verification</Link>
            )}
          </div>
        </div>

        <section className={`verdict ${tone}`} aria-labelledby="verdict">
          <VerdictIcon size={29} strokeWidth={2.1} />
          <div>
            <h1 id="verdict">
              <span>{run.decision_label || run.phase}:</span>{' '}
              {f ? `${f.consumer_id} · ${f.rule_id} (${f.classification.replace('_', ' ')})` : (run.summary || `Run ${run.phase}`)}
            </h1>
            <p>{f ? f.explanation : run.summary}</p>
          </div>
        </section>

        <section aria-labelledby="comparison">
          <div className="comparison-title flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 id="comparison">{f?.consumer_id || run.repository}</h2>
            <span>{f ? `Scenario ${f.scenario_id} · Rule ${f.rule_id}` : `Revisions ${run.base_revision} → ${run.candidate_revision}`}</span>
          </div>
          <div className="providers grid md:grid-cols-3">
            <article className="provider pass">
              <div className="flex items-center justify-between gap-2">
                <h3>Old provider</h3>
                <span className="badge"><CircleCheck size={15} />Baseline</span>
              </div>
              <div className="amount">{f ? formatMoneyValue(f.baseline_observed_value) : 'Passed'}</div>
              <div className="breakdown font-mono text-xs">{run.base_revision}</div>
            </article>
            <article className={`provider ${f?.raw_violation === 'fail' ? 'fail' : 'pass'}`}>
              <div className="flex items-center justify-between gap-2">
                <h3>New provider</h3>
                <span className="badge">
                  {f?.raw_violation === 'fail' ? <CircleX size={15} /> : <CircleCheck size={15} />}
                  {f?.raw_violation === 'fail' ? 'Fail' : 'Pass'}
                </span>
              </div>
              <div className="amount">{f ? formatMoneyValue(f.candidate_observed_value) : 'No violation'}</div>
              <div className="breakdown font-mono text-xs">{run.candidate_revision}</div>
            </article>
            <article className={`provider ${verifiedLink?.cleared ? 'pass' : 'pending'}`}>
              <div className="flex items-center justify-between gap-2">
                <h3>With fix</h3>
                <span className="badge">
                  {verifiedLink?.cleared ? <CircleCheck size={15} /> : <Clock3 size={15} />}
                  {verifiedLink?.cleared ? 'Verified' : verifiedLink ? 'Running' : 'Not run yet'}
                </span>
              </div>
              <div className="amount">{verifiedLink?.cleared ? 'Cleared' : '—'}</div>
              <div className="breakdown">
                {verifiedLink ? <Link to={`/runs/${verifiedLink.verification_run_id}/verify`} className="text-primary underline">Inspect verification run</Link> : 'Awaiting fix verification'}
              </div>
            </article>
          </div>
        </section>

        <div className="details grid gap-8">
          <div>
            <section aria-labelledby="trace">
              <h2 id="trace">Where it first differs</h2>
              {baseSteps.length === 0 ? (
                <div className="it-card it-sub">
                  {f?.first_divergence
                    ? `Step ${f.first_divergence.step_index}: ${f.first_divergence.title} (${f.first_divergence.source_location})`
                    : 'No divergent trace step recorded for this run.'}
                </div>
              ) : (
                <ol className="steps">
                  {baseSteps.map((st, idx) => {
                    const isFirst = st.index === firstDiffIdx
                    const expanded = effectiveOpen === st.index
                    const cSt = candSteps[idx]
                    const view = viewByStep[st.index] ?? 'Response'
                    const Icon = isFirst ? CircleX : st.index < firstDiffIdx ? CircleCheck : CircleMinus
                    return (
                      <li key={st.index} className={isFirst ? 'divergent' : ''}>
                        <button
                          type="button"
                          className="step"
                          aria-expanded={expanded}
                          aria-controls={`step-${st.index}`}
                          onClick={() => setOpenStep(expanded ? -1 : st.index)}
                        >
                          <Icon size={20} className={isFirst ? 'text-fail' : st.index < firstDiffIdx ? 'text-pass' : 'text-secondary'} />
                          <span>{st.title}</span>
                          {isFirst && <span className="difference">First difference</span>}
                          <ChevronDown size={17} className="chevron" />
                        </button>
                        <div id={`step-${st.index}`} hidden={!expanded}>
                          {expanded && (
                            <div className="evidence">
                              <div className="choices flex gap-1" role="group" aria-label={`Inspect ${st.title}`}>
                                {['Request', 'Response', 'Code line'].map((lbl) => (
                                  <button
                                    type="button"
                                    key={lbl}
                                    aria-pressed={view === lbl}
                                    onClick={() => setViewByStep((p) => ({ ...p, [st.index]: lbl }))}
                                  >
                                    {lbl}
                                  </button>
                                ))}
                              </div>
                              {view === 'Response' && (
                                <div className="code-block">
                                  <div><span>Old</span><code>{JSON.stringify(st.response)}</code></div>
                                  <div><span>New</span><code>{JSON.stringify(cSt?.response ?? {})}</code></div>
                                </div>
                              )}
                              {view === 'Request' && <pre>{st.operation}{'\n'}{JSON.stringify(st.request, null, 2)}</pre>}
                              {view === 'Code line' && <pre><span className="text-secondary">{st.source_location}</span>{'\n'}{st.code_line}</pre>}
                            </div>
                          )}
                        </div>
                      </li>
                    )
                  })}
                </ol>
              )}
            </section>
            {proposal && (
              <aside className="suggestion">
                <Sparkles size={18} />
                <div>
                  <h3>{proposal.model_identifier.includes('no-llm') ? 'Proposed repair reference (no LLM configured)' : 'AI suggestion'}</h3>
                  <p>{proposal.explanation}</p>
                </div>
              </aside>
            )}
          </div>

          <section aria-labelledby="trust">
            <h2 id="trust">Why trust this</h2>
            <div className="trust">
              <div className="trust-item">
                <ShieldCheck size={19} />
                <div>
                  <h3>Approved rules &amp; observed ledger counts</h3>
                  <p>Deterministic evaluator · Digest <code className="text-xs">{run.policy_digest.slice(0, 14)}…</code></p>
                  <ol className="rules">
                    {evalsForTarget.map((ev) => (
                      <li key={`${ev.scenario_id}-${ev.rule_id}`}>
                        {ev.classification === 'pass'
                          ? <CircleCheck size={16} className="text-pass" />
                          : <CircleX size={16} className="text-fail" />}
                        <span>
                          <strong>{ev.rule_id}</strong> {ev.notes}{' '}
                          <b className={ev.classification === 'pass' ? 'text-pass' : 'text-fail'}>
                            {ev.classification === 'pass' ? 'Passed' : ev.classification.replace('_', ' ')}
                          </b>
                        </span>
                      </li>
                    ))}
                  </ol>
                </div>
              </div>
              {controlEval && (
                <div className="trust-item">
                  <CircleCheck size={18} className="text-pass" />
                  <div>
                    <h3>Control passed</h3>
                    <p>{controlEval.consumer_id} ({controlEval.scenario_id}): {controlEval.notes}</p>
                  </div>
                </div>
              )}
              {baselineFaultEval && (
                <div className="trust-item">
                  <TriangleAlert size={18} className="text-warn" />
                  <div>
                    <h3>{baselineFaultEval.classification === 'baseline_fault' ? 'Baseline fault isolated' : 'Pre-existing fault'}</h3>
                    <p>{baselineFaultEval.scenario_id} ({baselineFaultEval.rule_id}): {baselineFaultEval.notes}</p>
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      </main>

      <footer>
        <div className="frame action-row">
          <button
            type="button"
            className="action primary"
            disabled={!proposal}
            onClick={() => setModal('review')}
          >
            <span>Review proposed fix</span><ArrowRight size={18} />
          </button>
          <button
            type="button"
            className="action"
            disabled={!f || replayMut.isPending}
            onClick={() => replayMut.mutate()}
          >
            <RotateCcw size={16} />{replayMut.isPending ? 'Queueing…' : 'Replay this case'}
          </button>
          <button
            type="button"
            className="action"
            disabled={!f}
            onClick={() => setModal('waiver')}
          >
            <Flag size={16} />Mark as intended
          </button>
        </div>
        <div className="frame notice" role="status">{notice || (!modal && error)}</div>
      </footer>

      {modal === 'review' && proposal && (
        <Modal title="Review proposed fix" close={() => setModal(null)}>
          <div className="proposal-label">
            <Sparkles size={16} />{proposal.model_identifier} · Not verified
          </div>
          <p>{proposal.explanation}</p>
          <div className="diff">
            <code>{proposal.target_path}</code>
            <pre className="removed">- {proposal.before_snippet}</pre>
            <pre className="added">+ {proposal.after_snippet}</pre>
          </div>
          <div className="flex flex-wrap gap-2 mt-4">
            <button
              type="button"
              className="action primary"
              disabled={verifyMut.isPending}
              onClick={() => verifyMut.mutate()}
            >
              {verifyMut.isPending ? 'Queueing verification…' : 'Run linked fix verification'}
            </button>
            <button type="button" className="action" onClick={() => setModal(null)}>Back to finding</button>
          </div>
        </Modal>
      )}

      {modal === 'waiver' && f && (
        <Modal title="Mark as intended" close={() => { setModal(null); setError('') }}>
          <p>Record an audited scoped waiver for <code>{f.rule_id}</code>. The raw failed observation remains preserved.</p>
          <form onSubmit={submitWaiver} noValidate>
            <label>Owner<input name="owner" required /></label>
            <label>Reason<textarea name="reason" required /></label>
            <label>Expiry date<input name="expires" type="date" min={localDate()} required /></label>
            {error && <p role="alert">{error}</p>}
            <button type="submit" disabled={waiverMut.isPending} className="action primary">Save scoped waiver</button>
          </form>
        </Modal>
      )}
    </>
  )
}
