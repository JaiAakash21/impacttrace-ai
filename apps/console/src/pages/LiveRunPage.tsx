import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, ShieldCheck, Sparkles, Wrench } from 'lucide-react'
import { api, API_BASE_URL, type RunEventItem } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

const ORDERED_STAGES = [
  { key: 'change_analyst', label: 'Change Analyst', kind: 'AI agent' },
  { key: 'impact_mapper', label: 'Impact Mapper', kind: 'AI agent' },
  { key: 'probe_designer', label: 'Probe Designer', kind: 'AI agent' },
  { key: 'replay', label: 'Execution Runner', kind: 'Isolated replay' },
  { key: 'evaluation', label: 'Rule Evaluator', kind: 'Deterministic (no AI)' },
  { key: 'skeptic', label: 'Skeptic', kind: 'AI agent' },
  { key: 'repair_agent', label: 'Repair Agent', kind: 'AI agent (proposal only)' },
  { key: 'reporting', label: 'Check & Report', kind: 'Evidence publisher' },
]

export function LiveRunPage() {
  const { runId = '' } = useParams()
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const [events, setEvents] = useState<RunEventItem[]>([])
  const [sseMode, setSseMode] = useState<'connecting' | 'streaming' | 'polling'>('connecting')
  const [artifactChecks, setArtifactChecks] = useState<Record<string, { status: number; sha256Header: string; computedSha256: string; backend: string; redacted: boolean; sizeBytes: number; match: boolean } | { error: string }>>({})
  const lastSeqRef = useRef(0)

  const verifyArtifactMut = useMutation({
    mutationFn: (artifactId: string) => api.verifyArtifact(runId, artifactId, authToken),
    onSuccess: (res, artifactId) => {
      setArtifactChecks((prev) => ({ ...prev, [artifactId]: res }))
    },
    onError: (err, artifactId) => {
      setArtifactChecks((prev) => ({ ...prev, [artifactId]: { error: err instanceof Error ? err.message : 'Verification failed.' } }))
    },
  })

  const runQ = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId, authToken),
    refetchInterval: (q) => {
      const p = q.state.data?.phase
      return p && !['complete', 'cancelled', 'superseded', 'system_error'].includes(p) ? 4000 : false
    },
  })

  // Authenticated fetch-based SSE reader supporting Authorization header, Last-Event-ID resume,
  // snapshot recovery, and bounded fallback polling when streaming drops.
  useEffect(() => {
    if (!runId) return
    let cancelled = false
    const controller = new AbortController()
    let retries = 0

    async function connect() {
      while (!cancelled && retries < 4) {
        try {
          const headers: Record<string, string> = { Accept: 'text/event-stream' }
          if (authToken) headers.Authorization = `Bearer ${authToken}`
          if (lastSeqRef.current > 0) headers['Last-Event-ID'] = String(lastSeqRef.current)
          const resp = await fetch(`${API_BASE_URL}/v1/runs/${encodeURIComponent(runId)}/events?since=${lastSeqRef.current}`, {
            headers,
            signal: controller.signal,
          })
          if (!resp.ok || !resp.body) throw new Error(`SSE HTTP ${resp.status}`)
          setSseMode('streaming')
          retries = 0
          const reader = resp.body.getReader()
          const decoder = new TextDecoder()
          let buf = ''
          while (!cancelled) {
            const { value, done } = await reader.read()
            if (done) break
            buf += decoder.decode(value, { stream: true })
            const frames = buf.split('\n\n')
            buf = frames.pop() ?? ''
            for (const frame of frames) {
              const dataLine = frame.split('\n').find((l) => l.startsWith('data:'))
              if (!dataLine) continue
              try {
                const parsed = JSON.parse(dataLine.slice(5).trim()) as RunEventItem
                if (parsed.sequence > lastSeqRef.current) lastSeqRef.current = parsed.sequence
                setEvents((prev) => (prev.some((x) => x.sequence === parsed.sequence) ? prev : [...prev, parsed]))
                qc.invalidateQueries({ queryKey: ['run', runId] })
              } catch {
                // ignore malformed frame
              }
            }
          }
          if (cancelled) break
          await qc.invalidateQueries({ queryKey: ['run', runId] })
          break
        } catch {
          if (cancelled) break
          retries += 1
          setSseMode('polling')
          await qc.invalidateQueries({ queryKey: ['run', runId] })
          await new Promise((r) => setTimeout(r, 1500 * retries))
        }
      }
    }

    connect()
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [runId, authToken, qc])

  const cancelMut = useMutation({
    mutationFn: () => api.cancelRun(runId, 'Cancelled from Live run console.', authToken),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['run', runId] }),
  })

  if (runQ.isLoading) return <main id="main" className="frame it-page" role="status">Loading live run…</main>
  if (runQ.isError || !runQ.data) return <main id="main" className="frame it-page"><div className="it-banner it-banner-fail">Run not found or API unavailable.</div></main>

  const run = runQ.data
  const terminal = ['complete', 'cancelled', 'superseded', 'system_error'].includes(run.phase)
  const cov = run.coverage as { mandatory_scenarios_completed?: number; mandatory_scenarios_total?: number }

  return (
    <main id="main" className="frame it-page">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="it-h1">Live run</h1>
          <p className="it-sub font-mono text-xs break-all">{run.id}</p>
          <p className="it-sub">
            {run.repository}{run.pull_request ? ` · PR #${run.pull_request}` : ''} · Stream: {sseMode}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <StatusBadge value={run.decision || run.phase} labelOverride={run.decision_label || undefined} />
          {!terminal && (
            <button type="button" className="action" disabled={cancelMut.isPending} onClick={() => cancelMut.mutate()}>
              <Ban size={15} /> Cancel run
            </button>
          )}
          <Link to={`/runs/${run.id}`} className="action primary">Open finding</Link>
        </div>
      </div>

      {run.provenance === 'connected_pull_request' && run.run_kind === 'verification' && run.phase === 'awaiting_evidence' && (
        <section className="it-card mt-5" aria-labelledby="github-repair-run">
          <h2 id="github-repair-run">Start the reviewed verification in GitHub</h2>
          <p className="it-sub mt-2">Open the Semantic Verification workflow and choose the branch at the candidate provider commit below. Use these inputs to attach its evidence to this repair.</p>
          <p className="it-sub mt-2">The installed App has read access to Actions. A repository maintainer starts this workflow.</p>
          <pre className="font-mono text-xs whitespace-pre-wrap break-all mt-3">{JSON.stringify({
            base_sha: run.base_revision,
            head_sha: run.candidate_revision,
            consumer_revision: Object.values(run.consumer_revisions)[0] || '',
            impacttrace_run_id: run.id,
          }, null, 2)}</pre>
          <a className="action primary mt-3" href={`https://github.com/${run.repository}/actions`} target="_blank" rel="noreferrer">Open GitHub Actions</a>
        </section>
      )}

      <section className="it-stats-row mt-5">
        <div className="it-stat"><span className="it-stat-label">Mandatory coverage</span><strong>{cov.mandatory_scenarios_total ? `${cov.mandatory_scenarios_completed ?? 0} / ${cov.mandatory_scenarios_total}` : 'Pending'}</strong></div>
        <div className="it-stat"><span className="it-stat-label">Replay duration</span><strong>{run.elapsed_ms ? `${(run.elapsed_ms / 1000).toFixed(2)}s` : '—'}</strong></div>
        <div className="it-stat"><span className="it-stat-label">Model tokens</span><strong>{(run.model_input_tokens + run.model_output_tokens).toLocaleString()}</strong></div>
        <div className="it-stat"><span className="it-stat-label">Measured model cost</span><strong>{run.model_cost_usd > 0 ? `$${run.model_cost_usd.toFixed(5)}` : 'No model calls'}</strong></div>
      </section>

      <section className="it-section">
        <h2 className="mb-3">Investigation timeline</h2>
        <ol className="it-timeline">
          {ORDERED_STAGES.map((stage) => {
            const agentRec = run.agents.find((a) => a.role === stage.key)
            let status = 'pending'
            let summary = 'Waiting for stage.'
            if (agentRec) {
              status = agentRec.status
              summary = agentRec.summary
            } else if (stage.key === 'replay') {
              status = ['evaluation', 'confirmation', 'reporting', 'complete'].includes(run.phase)
                ? 'completed'
                : run.phase === 'awaiting_evidence'
                  ? 'awaiting_evidence'
                  : run.phase === 'replay'
                    ? 'running'
                    : 'pending'
              summary = status === 'completed'
                ? `Executed isolated attempts in ${(run.elapsed_ms / 1000).toFixed(2)}s.`
                : status === 'awaiting_evidence'
                  ? 'Awaiting validated GitHub Actions evidence.'
                  : 'Isolated differential replay.'
            } else if (stage.key === 'evaluation') {
              status = ['confirmation', 'reporting', 'complete'].includes(run.phase) ? 'completed' : run.phase === 'evaluation' ? 'running' : 'pending'
              summary = run.decision_label ? `Deterministic verdict: ${run.decision_label}.` : 'Pure R1–R8 rule evaluation.'
            } else if (stage.key === 'repair_agent') {
              status = run.phase === 'complete' ? 'skipped' : 'pending'
              summary = run.phase === 'complete' ? 'Not invoked (no verified regression or model unavailable).' : 'Runs only on verified regression findings.'
            } else if (stage.key === 'reporting') {
              status = run.phase === 'complete' ? 'completed' : run.phase === 'reporting' ? 'running' : 'pending'
              summary = run.summary || 'Persist sanitized report and outbox.'
            }
            const isDet = stage.key === 'evaluation'
            const isRepair = stage.key === 'repair_agent'
            return (
              <li key={stage.key} className={`it-timeline-item ${isDet ? 'deterministic' : ''}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {isDet ? <ShieldCheck size={17} className="text-pass" /> : isRepair ? <Wrench size={16} className="text-primary" /> : <Sparkles size={16} className="text-primary" />}
                    <strong>{stage.label}</strong>
                    <span className="it-kind-tag">{stage.kind}</span>
                  </div>
                  <StatusBadge value={status} />
                </div>
                <p className="text-sm text-secondary mt-1">{summary}</p>
                {agentRec && (
                  <div className="text-xs font-mono text-secondary mt-1">
                    model={agentRec.model_identifier} · prompt={agentRec.prompt_revision} · tokens={agentRec.input_tokens}/{agentRec.output_tokens} · {agentRec.elapsed_ms}ms
                  </div>
                )}
              </li>
            )
          })}
        </ol>
      </section>

      {run.artifacts.length > 0 && (
        <section className="it-section">
          <h2 className="mb-3">Stored evidence artifacts</h2>
          <div className="it-card space-y-3">
            {run.artifacts.map((art) => {
              const check = artifactChecks[art.id]
              return (
                <div key={art.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2 last:border-b-0 last:pb-0">
                  <div className="min-w-0 flex-1">
                    <div className="font-mono text-xs text-ink break-all">{art.storage_key} ({art.size_bytes} bytes · {art.redacted ? 'redacted' : 'raw'})</div>
                    <div className="font-mono text-xs text-secondary break-all">Recorded digest: {art.sha256}</div>
                    {check && 'error' in check && (
                      <div role="alert" className="text-xs text-fail mt-1">{check.error}</div>
                    )}
                    {check && !('error' in check) && (
                      <div role="status" className={`font-mono text-xs mt-1 break-all ${check.match ? 'text-pass' : 'text-fail'}`}>
                        HTTP {check.status} · backend={check.backend} · {check.sizeBytes} bytes · redacted={String(check.redacted)} · {check.match ? 'SHA-256 verified' : 'DIGEST MISMATCH'} ({check.computedSha256})
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    className="action"
                    disabled={verifyArtifactMut.isPending}
                    onClick={() => verifyArtifactMut.mutate(art.id)}
                  >
                    Verify integrity
                  </button>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {events.length > 0 && (
        <section className="it-section">
          <h2 className="mb-3">Ordered event log</h2>
          <div className="it-card font-mono text-xs it-event-log">
            {events.map((e) => (
              <div key={e.sequence} className="it-event-line">
                <span className="text-secondary">#{e.sequence}</span>
                <span className="font-semibold">{e.stage}</span>
                <span>{e.summary}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  )
}
