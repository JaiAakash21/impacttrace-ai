import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { api, ApiError, formatProvenance } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

const PAGE_SIZE = 20

export function RunsListPage() {
  const authToken = useUiStore((s) => s.authToken)
  const [verdict, setVerdict] = useState('')
  const [repoQuery, setRepoQuery] = useState('')
  const [consumerQuery, setConsumerQuery] = useState('')
  const [prQuery, setPrQuery] = useState('')
  const [startedAfter, setStartedAfter] = useState('')
  const [startedBefore, setStartedBefore] = useState('')
  const [cursorHistory, setCursorHistory] = useState<string[]>([])
  const currentCursor = cursorHistory[cursorHistory.length - 1]

  const resetPaging = () => setCursorHistory([])

  const health = useQuery({ queryKey: ['health'], queryFn: api.health, retry: 1 })
  const connectedAuthRequired = Boolean(health.data?.connected_mode && !authToken)

  const runs = useQuery({
    queryKey: ['runs', { verdict, repoQuery, consumerQuery, prQuery, startedAfter, startedBefore, currentCursor, authToken }],
    queryFn: () =>
      api.listRuns(
        {
          verdict: verdict || undefined,
          repository: repoQuery.trim() || undefined,
          consumer: consumerQuery.trim() || undefined,
          pull_request: prQuery.trim() || undefined,
          started_after: startedAfter ? `${startedAfter}T00:00:00Z` : undefined,
          started_before: startedBefore ? `${startedBefore}T23:59:59Z` : undefined,
          limit: PAGE_SIZE,
          cursor: currentCursor,
        },
        authToken,
      ),
    enabled: !connectedAuthRequired,
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 1,
  })

  const totalCount = runs.data?.total_count ?? runs.data?.items.length ?? 0
  const offset = currentCursor ? Number(currentCursor) : 0

  return (
    <main id="main" className="frame it-page">
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div>
          <h1 className="it-h1">Runs</h1>
          <p className="it-sub">Ordered blocked first, held next, running, then cleared. Server-filtered and paginated.</p>
        </div>
        <Link to="/" className="action primary">New run</Link>
      </div>

      <div className="it-card mb-4">
        <div className="it-form-2">
          <label className="it-search">
            <Search size={16} className="text-secondary" />
            <span className="sr-only">Filter by repository</span>
            <input
              value={repoQuery}
              onChange={(e) => { setRepoQuery(e.target.value); resetPaging() }}
              placeholder="Repository…"
            />
          </label>
          <label className="it-field">
            <span className="sr-only">Filter by consumer</span>
            <input
              value={consumerQuery}
              onChange={(e) => { setConsumerQuery(e.target.value); resetPaging() }}
              placeholder="Consumer (e.g. checkout-a)…"
            />
          </label>
          <label className="it-field">
            <span className="sr-only">Filter by PR number</span>
            <input
              type="number"
              min={1}
              value={prQuery}
              onChange={(e) => { setPrQuery(e.target.value); resetPaging() }}
              placeholder="PR #"
            />
          </label>
          <label className="it-field">
            <span className="sr-only">Filter by verdict</span>
            <select value={verdict} onChange={(e) => { setVerdict(e.target.value); resetPaging() }}>
              <option value="">All verdicts</option>
              <option value="block">Blocked</option>
              <option value="hold">Inconclusive</option>
              <option value="pass_with_advisories">Pass with advisories</option>
              <option value="pass">No violation found</option>
              <option value="system_error">System error</option>
            </select>
          </label>
          <label className="it-field">
            <span className="text-xs text-secondary">Started after</span>
            <input
              type="date"
              value={startedAfter}
              onChange={(e) => { setStartedAfter(e.target.value); resetPaging() }}
            />
          </label>
          <label className="it-field">
            <span className="text-xs text-secondary">Started before</span>
            <input
              type="date"
              value={startedBefore}
              onChange={(e) => { setStartedBefore(e.target.value); resetPaging() }}
            />
          </label>
        </div>
      </div>

      {connectedAuthRequired || (runs.error instanceof ApiError && runs.error.status === 401) ? (
        <div className="it-card flex flex-wrap items-center justify-between gap-3 mt-4">
          <span className="it-sub">Sign in with GitHub to view workspace runs.</span>
          {health.data?.github_oauth_configured && (
            <a href={api.githubOAuthLoginUrl('/runs')} className="action primary">Sign in with GitHub</a>
          )}
        </div>
      ) : runs.isLoading ? (
        <div className="it-card it-sub mt-4">Loading runs…</div>
      ) : runs.isError ? (
        <div role="alert" className="it-banner it-banner-fail mt-4">
          Failed to load runs from the API. Verify the backend server is reachable and your session is active.
        </div>
      ) : null}
      {runs.data && runs.data.items.length === 0 && (
        <div className="it-card it-sub mt-4">
          No matching runs found. Adjust your filters or start an isolated replay from <Link to="/" className="text-primary underline">Start</Link>.
        </div>
      )}

      {runs.data && runs.data.items.length > 0 && (
        <>
          <div className="it-table-wrap mt-4">
            <table className="it-table">
              <thead>
                <tr>
                  <th>Verdict</th>
                  <th>Repository / PR</th>
                  <th>Provenance</th>
                  <th>Revisions</th>
                  <th>Coverage</th>
                  <th>Duration</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {runs.data.items.map((r) => {
                  const cov = r.coverage as { mandatory_scenarios_completed?: number; mandatory_scenarios_total?: number }
                  return (
                    <tr key={r.id}>
                      <td data-label="Verdict">
                        <StatusBadge value={r.decision || r.phase} labelOverride={r.decision_label || undefined} />
                      </td>
                      <td data-label="Repository / PR">
                        <div className="font-semibold text-ink">{r.repository}{r.pull_request ? ` · PR #${r.pull_request}` : ''}</div>
                        <div className="text-xs text-secondary">{r.summary || r.phase}</div>
                      </td>
                      <td data-label="Provenance" className="text-xs text-secondary">{formatProvenance(r.provenance)}</td>
                      <td data-label="Revisions" className="font-mono text-xs text-secondary">
                        {r.base_revision.slice(0, 12)} → {r.candidate_revision.slice(0, 12)}
                      </td>
                      <td data-label="Coverage" className="text-xs text-secondary">
                        {cov.mandatory_scenarios_total ? `${cov.mandatory_scenarios_completed ?? 0}/${cov.mandatory_scenarios_total}` : '—'}
                      </td>
                      <td data-label="Duration" className="text-xs text-secondary font-mono">
                        {r.elapsed_ms ? `${(r.elapsed_ms / 1000).toFixed(1)}s` : '—'}
                      </td>
                      <td data-label="Actions">
                        <div className="flex flex-wrap md:flex-nowrap gap-2">
                          <Link to={`/runs/${r.id}`} className="it-link-btn primary-link">Finding</Link>
                          <Link to={`/runs/${r.id}/live`} className="it-link-btn">Live</Link>
                          {r.parent_run_id && (
                            <Link to={`/runs/${r.id}/verify`} className="it-link-btn">Fix check</Link>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 mt-4 text-xs text-secondary">
            <span>
              Showing {offset + 1}–{offset + runs.data.items.length} of {totalCount} run(s)
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                className="it-link-btn inline-flex items-center gap-1"
                disabled={cursorHistory.length === 0}
                onClick={() => setCursorHistory((prev) => prev.slice(0, -1))}
              >
                <ChevronLeft size={14} /> Previous
              </button>
              <button
                type="button"
                className="it-link-btn inline-flex items-center gap-1"
                disabled={!runs.data.next_cursor}
                onClick={() => runs.data?.next_cursor && setCursorHistory((prev) => [...prev, runs.data.next_cursor!])}
              >
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        </>
      )}
    </main>
  )
}
