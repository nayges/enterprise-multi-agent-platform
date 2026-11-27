import { NavLink, Outlet } from 'react-router-dom'
import { useApp } from './state'
import { ErrorBox } from './ui'

const NAV = [
  { to: '/', label: 'Tasks' },
  { to: '/approvals', label: 'Approvals' },
  { to: '/events', label: 'Event log' },
  { to: '/dashboard', label: 'Dashboard' },
  { to: '/evaluation', label: 'Evaluation' },
  { to: '/policies', label: 'Tools & policies' },
  { to: '/about', label: 'How it works' },
]

export default function Layout() {
  const { config, error, reload } = useApp()
  return (
    <div className="min-h-screen">
      {config?.mode === 'demo' && (
        <div data-testid="demo-banner" className="bg-amber-100 px-4 py-2 text-center text-xs text-amber-900">
          <strong>Demo mode</strong> · fictional company, synthetic CRM/helpdesk/billing data · agents: {config.agents} ·
          router: {config.router} · costs are simulated · write actions only touch a local table — nothing is sent anywhere
        </div>
      )}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-4 px-4 py-3">
          <div className="flex items-center gap-2">
            <img src="/favicon.svg" alt="" className="h-7 w-7" />
            <span className="font-semibold text-slate-900">Multi-Agent Platform</span>
            <span className="hidden text-xs text-slate-500 sm:inline">· Acme Cloud Co. (fictional)</span>
          </div>
          <nav aria-label="Main" className="flex flex-wrap gap-1">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.to === '/'}
                className={({ isActive }) => `rounded-md px-3 py-1.5 text-sm ${isActive ? 'bg-indigo-50 font-medium text-indigo-800' : 'text-slate-600 hover:bg-slate-100'}`}>
                {n.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6">
        {error && <div className="mb-4"><ErrorBox error={error} onRetry={reload} /></div>}
        {config ? <Outlet /> : !error && <p className="text-sm text-slate-500">Loading…</p>}
      </main>
    </div>
  )
}
