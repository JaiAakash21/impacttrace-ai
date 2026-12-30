import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { api, formatProvenance } from '../api/client'
import { useUiStore } from '../store/uiStore'
import { StatusBadge } from '../components/StatusBadge'

export function RunsListPage() {
  const authToken = useUiStore((s) => s.authToken)
  const [verdict, setVerdict] = useState('')
  const [repoQuery, setRepoQuery] = useState('')

  const runs = useQuery({
    queryKey: ['runs', { verdict, repoQuery }],
    queryFn: () =>
      api.listRuns(
        { verdict: verdict || undefined, repository: repoQuery.trim() || undefined, limit: 50 },
        authToken,
      ),
    retry: 1,
  })

  return (
    <main id="main" className="frame it-page">
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div>
          <h1 className="it-h1">Runs</h1>
          <p className="it-sub">Ordered blocked first, held next, running, then cleared.</p>
        </div>
        <Link to="/" className="action primary">New demo run</Link>
      </div>

      <div className="it-filter-bar">
        <label className="it-search">
          <Search size={16} className="text-secondary" />
          <span className="sr-only">Filter by repository</span>
          <input
            value={repoQuery}
            onChange={(e) => setRepoQuery(e.target.value)}
            placeholder="Filter by repository…"
          />
        </label>
        <label className="it-select-wrap">
          <span className="sr-only">Filter by verdict</span>
          <select value={verdict} onChange={(e) => setVerdict(e.target.value)}>
            <option value="">All verdicts</option>
            <option value="block">Blocked</option>
            <option value="hold">Inconclusive</option>
            <option value="pass_with_advisories">Pass with advisories</option>
            <option value="pass">No violation found</option>
            <option value="system_error">System error</option>
          </select>
        </label>
      </div>

      {runs.isLoading && <div className="it-card it-sub mt-4">Loading runs…</div>}
      {runs.isError && (
        <div role="alert" className="it-banner it-banner-fail mt-4">
          Failed to load runs from the API. Verify the backend server is reachable.
        </div>
      )}
      {runs.data && runs.data.items.length === 0 && (
        <div className="it-card it-sub mt-4">
          No matching runs found. Start an isolated replay from <Link to="/" className="text-primary underline">Start</Link>.
        </div>
      )}

      {runs.data && runs.data.items.length > 0 && (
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
      )}
    </main>
  )
}
