import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AppShell } from './components/AppShell'
import { FindingScreen } from './FindingScreen'
import { findingData } from './finding'
import { StartPage } from './pages/StartPage'
import { RunsListPage } from './pages/RunsListPage'
import { RunFindingPage } from './pages/RunFindingPage'
import { FixCheckPage } from './pages/FixCheckPage'
import { LiveRunPage } from './pages/LiveRunPage'
import { RulesPage } from './pages/RulesPage'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
    },
  },
})

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          {/* Standalone approved Phase 0 synthetic Finding reference screen */}
          <Route path="/finding-preview" element={<FindingScreen data={findingData} />} />
          <Route path="/" element={<AppShell><StartPage /></AppShell>} />
          <Route path="/runs" element={<AppShell><RunsListPage /></AppShell>} />
          <Route path="/runs/:runId" element={<AppShell><RunFindingPage /></AppShell>} />
          <Route path="/runs/:runId/verify" element={<AppShell><FixCheckPage /></AppShell>} />
          <Route path="/runs/:runId/live" element={<AppShell><LiveRunPage /></AppShell>} />
          <Route path="/rules" element={<AppShell><RulesPage /></AppShell>} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
