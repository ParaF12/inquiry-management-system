import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { homePathFor, isAdmin, isStaff } from '@/lib/roles'
import { AppShell } from '@/components/AppShell'
import { LoadingState } from '@/components/shared'
import { LoginPage } from '@/pages/auth/LoginPage'
import { RegisterPage } from '@/pages/auth/RegisterPage'
import { CustomerDashboard } from '@/pages/customer/CustomerDashboard'
import { CreateInquiryPage } from '@/pages/customer/CreateInquiryPage'
import { MyInquiriesPage } from '@/pages/customer/MyInquiriesPage'
import { ProfilePage } from '@/pages/customer/ProfilePage'
import { AgentDashboard } from '@/pages/agent/AgentDashboard'
import { AssignedInquiriesPage } from '@/pages/agent/AssignedInquiriesPage'
import { TeamQueuePage } from '@/pages/agent/TeamQueuePage'
import { SLAMonitorPage } from '@/pages/agent/SLAMonitorPage'
import { AdminOverview } from '@/pages/admin/AdminOverview'
import { AdminAnalytics } from '@/pages/admin/AdminAnalytics'
import { UserManagementPage } from '@/pages/admin/UserManagementPage'
import { AgentManagementPage } from '@/pages/admin/AgentManagementPage'
import { DepartmentManagementPage } from '@/pages/admin/DepartmentManagementPage'
import { SLAReportsPage } from '@/pages/admin/SLAReportsPage'
import { EscalationManagementPage } from '@/pages/admin/EscalationManagementPage'
import { AuditLogsPage } from '@/pages/admin/AuditLogsPage'
import { InquiryDetailPage } from '@/features/inquiries/InquiryDetailPage'
import type { ReactNode } from 'react'

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <LoadingState label="Restoring session…" />
  if (!user) return <Navigate to="/login" replace />
  return <>{children}</>
}

function RequireRole({
  allow,
  children,
}: {
  allow: (u: NonNullable<ReturnType<typeof useAuth>['user']>) => boolean
  children: ReactNode
}) {
  const { user } = useAuth()
  if (!user) return <Navigate to="/login" replace />
  if (!allow(user)) return <Navigate to={homePathFor(user)} replace />
  return <>{children}</>
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />

      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        {/* Customer portal */}
        <Route
          path="/portal/*"
          element={
            <RequireRole allow={(u) => !isStaff(u) && !isAdmin(u)}>
              <Routes>
                <Route index element={<Navigate to="dashboard" replace />} />
                <Route path="dashboard" element={<CustomerDashboard />} />
                <Route path="inquiries" element={<MyInquiriesPage />} />
                <Route path="inquiries/new" element={<CreateInquiryPage />} />
                <Route path="inquiries/:id" element={<InquiryDetailPage />} />
                <Route path="profile" element={<ProfilePage />} />
                <Route path="*" element={<Navigate to="dashboard" replace />} />
              </Routes>
            </RequireRole>
          }
        />

        {/* Agent workspace */}
        <Route
          path="/workspace/*"
          element={
            <RequireRole allow={(u) => isStaff(u) || isAdmin(u)}>
              <Routes>
                <Route index element={<Navigate to="dashboard" replace />} />
                <Route path="dashboard" element={<AgentDashboard />} />
                <Route path="assigned" element={<AssignedInquiriesPage />} />
                <Route path="queue" element={<TeamQueuePage />} />
                <Route path="inquiries/:id" element={<InquiryDetailPage />} />
                <Route path="sla" element={<SLAMonitorPage />} />
                <Route path="*" element={<Navigate to="dashboard" replace />} />
              </Routes>
            </RequireRole>
          }
        />

        {/* Management dashboard */}
        <Route
          path="/admin/*"
          element={
            <RequireRole allow={(u) => isAdmin(u)}>
              <Routes>
                <Route index element={<Navigate to="overview" replace />} />
                <Route path="overview" element={<AdminOverview />} />
                <Route path="analytics" element={<AdminAnalytics />} />
                <Route path="users" element={<UserManagementPage />} />
                <Route path="agents" element={<AgentManagementPage />} />
                <Route path="departments" element={<DepartmentManagementPage />} />
                <Route path="sla" element={<SLAReportsPage />} />
                <Route path="escalations" element={<EscalationManagementPage />} />
                <Route path="audit-logs" element={<AuditLogsPage />} />
                <Route path="*" element={<Navigate to="overview" replace />} />
              </Routes>
            </RequireRole>
          }
        />

        <Route path="/" element={<RootRedirect />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

function RootRedirect() {
  const { user, loading } = useAuth()
  if (loading) return <LoadingState />
  return <Navigate to={homePathFor(user)} replace />
}
