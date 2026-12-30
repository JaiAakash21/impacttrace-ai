import { Link, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, CheckCircle2, CircleX, Clock3, ShieldCheck } from 'lucide-react'
import { api, formatMoneyValue } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

export function FixCheckPage() {
  const { runId = '' } = useParams()
  const authToken = useUiStore((s) => s.authToken)
  const runQ = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId, authToken),
    refetchInterval: (q) => {
      const p = q.state.data?.phase
      return p && !['complete', 'cancelled', 'superseded', 'system_error', 'awaiting_evidence'].includes(p) ? 2000 : false
    },
  })

  if (runQ.isLoading) return <main id="main" className="frame it-page" role="status">Loading fix verification…</main>
  if (runQ.isError || !runQ.data) return <main id="main" className="frame it-page"><div className="it-banner it-banner-fail">Could not load verification run.</div></main>

  const run = runQ.data
  const link = run.verification_links.find((v) => v.verification_run_id === run.id) ?? run.verification_links[0]
  const check = link?.result
  const done = run.phase === 'complete'

  // Derive checklist labels strictly from run data — zero hardcoded domain or consumer labels!
  const consumers = Array.from(new Set(run.evaluations.map((e) => e.consumer_id)))
  const controlLabel = consumers.length > 1
    ? `Unaffected control consumer(s) (${consumers.slice(1).join(', ')})`
    : 'Unaffected control consumer check'
  const effectRules = Array.from(new Set(run.evaluations.filter((e) => e.rule_id === 'R3' || e.rule_id === 'R8').map((e) => e.rule_id)))
  const effectLabel = effectRules.length > 0
    ? `Downstream effect integrity (${effectRules.join(', ')})`
    : 'Observed business-effect counts'

  const checklist = [
    { label: 'Original failing case', ok: check?.original_case_passed },
    { label: controlLabel, ok: check?.control_case_passed },
    { label: 'Alternate selection / secondary scenario cases', ok: check?.alternate_selection_passed },
    { label: 'Full mandatory scenario suite', ok: check?.mandatory_suite_passed },
    { label: effectLabel, ok: check?.r3_counts_verified },
  ]

  return (
    <main id="main" className="frame it-page">
      <Link to={run.parent_run_id ? `/runs/${run.parent_run_id}` : `/runs/${run.id}`} className="it-back-link">
        <ArrowLeft size={16} /> Back to parent finding
      </Link>

      <section className={`verdict mt-4 ${done && run.decision === 'pass' ? 'pass' : done && run.decision === 'block' ? 'fail' : 'warn'}`}>
        {done && run.decision === 'pass' ? <ShieldCheck size={28} /> : <Clock3 size={28} />}
        <div>
          <h1><span>{done ? (run.decision_label || run.decision) : run.phase.replace('_', ' ')}:</span> Fix verification run</h1>
          <p>{run.summary || `Checking linked repair ${run.id}. Parent evidence remains immutable.`}</p>
        </div>
      </section>

      <section className="it-grid-2 mt-6">
        <div className="it-card">
          <h2>Revision lineage</h2>
          <dl className="it-dl mt-3">
            <dt>Parent run</dt>
            <dd className="font-mono text-xs">{run.parent_run_id || '—'}</dd>
            <dt>Verification run</dt>
            <dd className="font-mono text-xs">{run.id}</dd>
            <dt>Provider versions</dt>
            <dd className="font-mono text-xs">{run.base_revision} → {run.candidate_revision}</dd>
            <dt>Reviewed fix digest</dt>
            <dd className="font-mono text-xs break-all">{link?.fix_digest || '—'}</dd>
            <dt>Report digest</dt>
            <dd className="font-mono text-xs break-all">{run.report_digest || 'Pending'}</dd>
          </dl>
        </div>

        <div className="it-card">
          <h2>Verification checklist</h2>
          <ul className="it-checklist mt-3">
            {checklist.map((item) => (
              <li key={item.label}>
                {item.ok === true
                  ? <CheckCircle2 size={18} className="text-pass" />
                  : item.ok === false
                    ? <CircleX size={18} className="text-fail" />
                    : <Clock3 size={18} className="text-secondary" />}
                <span className="flex-1">{item.label}</span>
                <StatusBadge value={item.ok === true ? 'passed' : item.ok === false ? 'failed' : done ? 'not_tested' : 'running'} />
              </li>
            ))}
          </ul>
          {check && check.missing_checks.length > 0 && (
            <ul className="it-list mt-3 text-fail text-xs">
              {check.missing_checks.map((m) => <li key={m}>{m}</li>)}
            </ul>
          )}
          {!check && done && (
            <p className="text-xs text-secondary mt-3">Verification checklist evidence was not attached to this run.</p>
          )}
        </div>
      </section>

      <section className="it-section">
        <h2 className="mb-3">Executed rule matrix</h2>
        {run.evaluations.length === 0 ? (
          <div className="it-card it-sub">No rule evaluations recorded yet.</div>
        ) : (
          <div className="it-table-wrap">
            <table className="it-table">
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th>Consumer</th>
                  <th>Rule</th>
                  <th>Baseline</th>
                  <th>Candidate</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {run.evaluations.map((ev) => (
                  <tr key={`${ev.scenario_id}-${ev.rule_id}`}>
                    <td data-label="Scenario" className="font-mono text-xs">{ev.scenario_id}</td>
                    <td data-label="Consumer">{ev.consumer_id}</td>
                    <td data-label="Rule" className="font-semibold">{ev.rule_id}</td>
                    <td data-label="Baseline" className="text-xs font-mono">{formatMoneyValue(ev.baseline_observed)} ({ev.baseline_pass_count}P/{ev.baseline_fail_count}F)</td>
                    <td data-label="Candidate" className="text-xs font-mono">{formatMoneyValue(ev.candidate_observed)} ({ev.candidate_pass_count}P/{ev.candidate_fail_count}F)</td>
                    <td data-label="Result"><StatusBadge value={ev.classification} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  )
}
