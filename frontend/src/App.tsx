import { Route, Routes } from 'react-router-dom'
import Layout from './Layout'
import AboutPage from './pages/AboutPage'
import ApprovalsPage from './pages/ApprovalsPage'
import DashboardPage from './pages/DashboardPage'
import EvaluationPage from './pages/EvaluationPage'
import EventsPage from './pages/EventsPage'
import PoliciesPage from './pages/PoliciesPage'
import TaskPage from './pages/TaskPage'
import TasksPage from './pages/TasksPage'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<TasksPage />} />
        <Route path="tasks/:id" element={<TaskPage />} />
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="events" element={<EventsPage />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="evaluation" element={<EvaluationPage />} />
        <Route path="policies" element={<PoliciesPage />} />
        <Route path="about" element={<AboutPage />} />
        <Route path="*" element={<p className="text-sm text-slate-600">Page not found.</p>} />
      </Route>
    </Routes>
  )
}
