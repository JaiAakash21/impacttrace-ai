import { useId, useRef, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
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
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const [openStep, setOpenStep] = useState<number | null>(null)
  const [viewByStep, setViewByStep] = useState<Record<number, string>>({})
  const [modal, setModal] = useState<'review' | 'waiver' | null>(null)
  const [fixDigestInput, setFixDigestInput] = useState('')
  const [fixTarget, setFixTarget] = useState<'consumer' | 'provider'>('consumer')
  const [controlledVariant, setControlledVariant] = useState<'checkout_a_fixed' | 'fixed'>('checkout_a_fixed')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const runQ = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId, authToken),
    refetchInterval: (q) => {
      const p = q.state.data?.phase
      return p && !['complete', 'cancelled', 'superseded', 'system_error', 'awaiting_evidence'].includes(p) ? 2000 : false
    },
  })

  const run = runQ.data
  const isConnected = run?.provenance === 'connected_pull_request'
  const isInventory = run?.repository.toLowerCase().includes('inventory') ?? false

  const requestedFindingId = searchParams.get('finding')
  const selectedFinding = run?.findings.find((item) => item.id === requestedFindingId)
    ?? run?.findings.find((item) => item.classification === 'regression')
    ?? run?.findings.find((item) => item.classification === 'intended_change')
    ?? run?.findings[0]

  const findingDetailQ = useQuery({
    queryKey: ['finding', selectedFinding?.id],
    queryFn: () => api.getFinding(selectedFinding!.id, authToken),
    enabled: Boolean(selectedFinding?.id),
  })

  const verifyMut = useMutation({
    mutationFn: () => {
      const digest = fixDigestInput.trim()
      if (!digest) throw new Error('Enter the reviewed immutable fix commit SHA or artifact digest.')
      return api.verifyRun(runId, {
        finding_id: selectedFinding?.id,
        fix_digest: digest,
        fix_target: isConnected ? fixTarget : undefined,
        checkout_a_variant: isConnected ? undefined : (isInventory ? 'fixed' : controlledVariant),
      }, authToken)
    },
    onSuccess: (res) => {
      setModal(null)
      setFixDigestInput('')
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.id}/live`)
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Could not launch verification run.'),
  })

  const replayMut = useMutation({
    mutationFn: () => api.replayFinding(selectedFinding!.id, authToken),
    onSuccess: (res) => {
      setNotice(`Replay queued: ${res.run_id}.`)
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${res.run_id}/live`)
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : 'Replay request failed.'),
  })

  const waiverMut = useMutation({
    mutationFn: (payload: { owner: string; reason: string; expires_at: string }) =>
      api.createWaiver(selectedFinding!.id, payload, authToken),
    onSuccess: () => {
      setModal(null)
      setError('')
      setNotice('Scoped waiver recorded with audit trail. Raw failed observation remains preserved.')
      qc.invalidateQueries({ queryKey: ['run', runId] })
      qc.invalidateQueries({ queryKey: ['finding', selectedFinding?.id] })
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
  const f = selectedFinding
  const tone = run.decision === 'block' ? 'fail' : run.decision === 'pass' ? 'pass' : 'warn'
  const VerdictIcon = run.decision === 'block' ? OctagonX : run.decision === 'pass' ? CircleCheck : run.decision === 'hold' ? CircleAlert : TriangleAlert

  const execIds = fd?.paired_execution_ids ?? []
  const baseExecId = execIds.find((id) => id.includes('-baseline-')) ?? execIds[0]
  const candExecId = execIds.find((id) => id.includes('-candidate-')) ?? execIds[2] ?? execIds[1]
  const baseSteps = baseExecId ? (fd?.trace_steps_by_execution?.[baseExecId] ?? []) : []
  const candSteps = candExecId ? (fd?.trace_steps_by_execution?.[candExecId] ?? []) : []
  const firstDiffIdx = f?.first_divergence?.step_index ?? 0
  const effectiveOpen = openStep === null ? (baseSteps.length > 0 ? firstDiffIdx : null) : openStep

  const evalsForTarget = run.evaluations.filter((e) => !f || e.scenario_id === f.scenario_id)
  const reportObj = (run.report ?? {}) as {
    consumers?: Array<{ id: string; slug: string }>
    policy_version?: string
    policy_id?: string
  }
  const controlEval = run.evaluations.find(
    (e) => e.classification === 'pass' && f && e.consumer_id !== f.consumer_id,
  )
  const baselineFaultEval = run.evaluations.find(
    (e) => e.classification === 'baseline_fault' || e.classification === 'pre_existing',
  )
  const proposal = fd?.repair_proposals?.[0]
  const verifiedLink = run.verification_links.find((v) => v.parent_run_id === run.id)
  const verificationDone = verifiedLink?.phase && ['complete', 'cancelled', 'superseded', 'system_error'].includes(verifiedLink.phase)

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

        {run.findings.length > 1 && (
          <div className="it-card mb-4 flex flex-wrap items-center gap-3">
            <label className="text-xs font-semibold text-secondary" htmlFor="finding-selector">
              Select finding ({run.findings.length} recorded)
            </label>
            <select
              id="finding-selector"
              className="it-inline-input font-mono text-xs flex-1 min-w-[200px]"
              value={f?.id || ''}
              onChange={(e) => {
                setOpenStep(null)
                setSearchParams({ finding: e.target.value })
              }}
            >
              {run.findings.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.rule_id} · {item.consumer_id} · {item.scenario_id} ({item.classification.replace('_', ' ')})
                </option>
              ))}
            </select>
          </div>
        )}

        <section className={`verdict ${tone}`} aria-labelledby="verdict">
          <VerdictIcon size={29} strokeWidth={2.1} />
          <div>
            <h1 id="verdict">
              <span>{run.decision_label || run.phase.replace('_', ' ')}:</span>{' '}
              {f ? `${f.consumer_id} · ${f.rule_id} (${f.classification.replace('_', ' ')})` : (run.summary || `Run ${run.phase}`)}
            </h1>
            <p>{f ? f.explanation : run.summary}</p>
          </div>
        </section>

        <section aria-labelledby="comparison">
          <div className="comparison-title flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 id="comparison">{f?.consumer_id || run.repository}</h2>
            <span>{f ? `Scenario ${f.scenario_id} · Rule ${f.rule_id} (rev ${f.rule_revision})` : `Revisions ${run.base_revision} → ${run.candidate_revision}`}</span>
          </div>
          <div className="providers grid md:grid-cols-3">
            <article className="provider pass">
              <div className="flex items-center justify-between gap-2">
                <h3>Old provider</h3>
                <span className="badge"><CircleCheck size={15} />Baseline</span>
              </div>
              <div className="amount">{f ? formatMoneyValue(f.baseline_observed_value) : (run.decision === 'pass' ? 'Passed' : 'Awaiting data')}</div>
              <div className="breakdown font-mono text-xs">{run.base_revision}</div>
            </article>
            <article className={`provider ${f?.raw_violation === 'fail' ? 'fail' : f ? 'pass' : 'pending'}`}>
              <div className="flex items-center justify-between gap-2">
                <h3>New provider</h3>
                <span className="badge">
                  {f?.raw_violation === 'fail' ? <CircleX size={15} /> : f ? <CircleCheck size={15} /> : <Clock3 size={15} />}
                  {f?.raw_violation === 'fail' ? 'Fail' : f ? 'Pass' : 'Pending'}
                </span>
              </div>
              <div className="amount">{f ? formatMoneyValue(f.candidate_observed_value) : (run.decision === 'pass' ? 'No violation' : 'Unavailable')}</div>
              <div className="breakdown font-mono text-xs">{run.candidate_revision}</div>
            </article>
            <article className={`provider ${verifiedLink?.cleared ? 'pass' : 'pending'}`}>
              <div className="flex items-center justify-between gap-2">
                <h3>With fix</h3>
                <span className="badge">
                  {verifiedLink?.cleared ? <CircleCheck size={15} /> : <Clock3 size={15} />}
                  {verifiedLink?.cleared ? 'Verified' : verificationDone ? 'Not cleared' : verifiedLink ? 'Running' : 'Not run yet'}
                </span>
              </div>
              <div className="amount">{verifiedLink?.cleared && f ? formatMoneyValue(f.expected_value) : '—'}</div>
              {verifiedLink && <div className="breakdown font-mono text-xs break-all">{verifiedLink.fix_digest}</div>}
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
                    : 'Trace steps are unavailable for this run (awaiting execution or no divergent step recorded).'}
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
            {proposal ? (
              <aside className="suggestion">
                <Sparkles size={18} />
                <div>
                  <h3>{proposal.model_identifier.includes('no-llm') ? 'Fixture reference patch (no LLM configured)' : 'AI-proposed repair'}</h3>
                  <p>{proposal.explanation}</p>
                </div>
              </aside>
            ) : (
              <div className="it-card it-sub mt-4">
                No automated repair proposal available for this finding.
              </div>
            )}
          </div>

          <section aria-labelledby="trust">
            <h2 id="trust">Why trust this</h2>
            <div className="trust">
              <div className="trust-item">
                <ShieldCheck size={19} />
                <div>
                  <h3>Approved rules &amp; observed evidence</h3>
                  <p>
                    Deterministic evaluator · Policy {reportObj.policy_version ? `v${reportObj.policy_version}` : 'frozen'} · Digest <code className="text-xs">{run.policy_digest.slice(0, 14)}…</code>
                  </p>
                  {evalsForTarget.length === 0 ? (
                    <p className="text-xs text-secondary mt-2">Rule evaluations pending or unavailable.</p>
                  ) : (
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
                  )}
                </div>
              </div>
              <div className="trust-item">
                <CircleCheck size={18} className={controlEval ? 'text-pass' : 'text-secondary'} />
                <div>
                  <h3>Control consumer</h3>
                  <p>
                    {controlEval
                      ? `${controlEval.consumer_id} (${controlEval.scenario_id}): ${controlEval.notes}`
                      : 'No passing separate control consumer recorded for this run.'}
                  </p>
                </div>
              </div>
              <div className="trust-item">
                <TriangleAlert size={18} className={baselineFaultEval ? 'text-warn' : 'text-secondary'} />
                <div>
                  <h3>Pre-existing / baseline faults</h3>
                  <p>
                    {baselineFaultEval
                      ? `${baselineFaultEval.scenario_id} (${baselineFaultEval.rule_id}): ${baselineFaultEval.notes}`
                      : 'None recorded in this run.'}
                  </p>
                </div>
              </div>
            </div>
          </section>
        </div>
      </main>

      <footer>
        <div className="frame action-row">
          <button
            type="button"
            className="action primary"
            disabled={!proposal && !(isConnected && selectedFinding?.classification === 'regression')}
            onClick={() => { setError(''); setModal('review') }}
          >
            <span>{proposal ? 'Review proposed fix' : 'Verify reviewed fix'}</span><ArrowRight size={18} />
          </button>
          <button
            type="button"
            className="action"
            disabled={!f || replayMut.isPending || isConnected}
            title={isConnected ? 'Connected PR replays run via GitHub Actions workflow' : undefined}
            onClick={() => replayMut.mutate()}
          >
            <RotateCcw size={16} />{replayMut.isPending ? 'Queueing…' : 'Replay this case'}
          </button>
          <button
            type="button"
            className="action"
            disabled={!f}
            onClick={() => { setError(''); setModal('waiver') }}
          >
            <Flag size={16} />Mark as intended
          </button>
        </div>
        <div className="frame notice" role="status">{notice || (!modal && error)}</div>
      </footer>

      {modal === 'review' && (
        <Modal title={proposal ? 'Review proposed fix' : 'Verify reviewed fix'} close={() => { setModal(null); setError('') }}>
          {proposal ? <><div className="proposal-label">
            <Sparkles size={16} />{proposal.model_identifier} · Not verified
          </div>
          <p>{proposal.explanation}</p>
          <div className="diff">
            <code>{proposal.target_path}</code>
            <pre className="removed">- {proposal.before_snippet}</pre>
            <pre className="added">+ {proposal.after_snippet}</pre>
          </div>
          </> : <p>Enter the commit containing your reviewed repair. Verification reruns the original case, controls and required suite.</p>}
          <div className="mt-4">
            <label className="it-field">
              <span>{isConnected ? 'Reviewed fix commit SHA (required)' : 'Immutable fix digest / label (required)'}</span>
              <input
                value={fixDigestInput}
                onChange={(e) => setFixDigestInput(e.target.value)}
                className="font-mono text-xs"
                placeholder={isConnected ? '40-char commit SHA of pushed fix' : 'e.g. sha256:... or commit SHA'}
                required
              />
            </label>
            {isConnected && (
              <label className="it-field mt-2">
                <span>Repair target</span>
                <select value={fixTarget} onChange={(e) => setFixTarget(e.target.value as 'consumer' | 'provider')}>
                  <option value="consumer">Consumer fix — keep both provider revisions</option>
                  <option value="provider">Provider fix — keep the consumer revision</option>
                </select>
              </label>
            )}
            {!isConnected && !isInventory && (
              <label className="it-field mt-2">
                <span>Controlled consumer variant</span>
                <select value={controlledVariant} onChange={(e) => setControlledVariant(e.target.value as 'checkout_a_fixed' | 'fixed')}>
                  <option value="checkout_a_fixed">checkout_a_fixed (controlled commerce repair)</option>
                </select>
              </label>
            )}
            {error && <p role="alert" className="text-fail text-xs mt-2">{error}</p>}
          </div>
          <div className="flex flex-wrap gap-2 mt-4">
            <button
              type="button"
              className="action primary"
              disabled={verifyMut.isPending || !fixDigestInput.trim()}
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
