import { useEffect, type ReactNode } from 'react'
import { NavLink, Link } from 'react-router-dom'
import { FlaskConical, GitBranch, LogOut, ShieldCheck } from 'lucide-react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { useUiStore } from '../store/uiStore'

export function AppShell({ children, subtitle }: { children: ReactNode; subtitle?: ReactNode }) {
  const qc = useQueryClient()
  const authToken = useUiStore((s) => s.authToken)
  const setAuthToken = useUiStore((s) => s.setAuthToken)

  // Consume GitHub OAuth callback fragment token and scrub URL immediately.
  useEffect(() => {
    const hash = window.location.hash
    if (hash.startsWith('#token=')) {
      const tok = decodeURIComponent(hash.slice('#token='.length)).trim()
      if (tok) setAuthToken(tok)
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
  }, [setAuthToken])

  const health = useQuery({
    queryKey: ['health'],
    queryFn: api.health,
    staleTime: 30_000,
    retry: 1,
  })
  const me = useQuery({
    queryKey: ['auth-me', authToken],
    queryFn: () => api.authMe(authToken),
    enabled: Boolean(authToken),
    retry: 0,
  })
  const modeLabel = health.data?.connected_mode
    ? 'Connected GitHub'
    : health.data?.github_app_configured
      ? 'GitHub App ready'
      : 'Controlled local'

  async function handleLogout() {
    if (authToken) {
      try {
        await api.logout(authToken)
      } catch {
        // clear local session regardless
      }
    }
    setAuthToken(null)
    qc.invalidateQueries()
  }

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="border-b border-line bg-white">
        <div className="frame header-row flex items-center">
          <Link to="/" className="brand flex items-center gap-2 text-ink no-underline">
            <span className="logo"><GitBranch size={20} strokeWidth={2.4} /></span>
            <span>ImpactTrace <span className="text-primary">AI</span></span>
          </Link>
          <nav aria-label="Primary navigation" className="it-nav flex items-center gap-1">
            <NavLink to="/" end className={({ isActive }) => isActive ? 'it-nav-link active' : 'it-nav-link'}>Start</NavLink>
            <NavLink to="/runs" className={({ isActive }) => isActive ? 'it-nav-link active' : 'it-nav-link'}>Runs</NavLink>
            <NavLink to="/rules" className={({ isActive }) => isActive ? 'it-nav-link active' : 'it-nav-link'}>Rules</NavLink>
            <NavLink to="/finding-preview" className={({ isActive }) => isActive ? 'it-nav-link active' : 'it-nav-link'}>Sample Finding</NavLink>
          </nav>
          <div className="it-header-right flex items-center gap-2">
            {subtitle}
            {me.data && !me.data.is_demo_guest && (
              <button type="button" className="it-link-btn inline-flex items-center gap-1" onClick={handleLogout} title="Sign out">
                <span>{me.data.name}</span>
                <LogOut size={13} />
              </button>
            )}
            <span className="demo inline-flex items-center gap-1.5">
              {health.data?.github_app_configured || health.data?.connected_mode ? <ShieldCheck size={14} /> : <FlaskConical size={14} />}
              {health.isError ? 'API offline' : modeLabel}
            </span>
          </div>
        </div>
      </header>
      {children}
    </>
  )
}
