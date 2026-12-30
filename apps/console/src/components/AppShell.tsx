import type { ReactNode } from 'react'
import { NavLink, Link } from 'react-router-dom'
import { FlaskConical, GitBranch, ShieldCheck } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

export function AppShell({ children, subtitle }: { children: ReactNode; subtitle?: ReactNode }) {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: api.health,
    staleTime: 30_000,
    retry: 1,
  })
  const modeLabel = health.data?.github_app_configured
    ? 'GitHub App ready'
    : 'Controlled local'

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
            <span className="demo inline-flex items-center gap-1.5">
              {health.data?.github_app_configured ? <ShieldCheck size={14} /> : <FlaskConical size={14} />}
              {health.isError ? 'API offline' : modeLabel}
            </span>
          </div>
        </div>
      </header>
      {children}
    </>
  )
}
