import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  BarChart3,
  Building2,
  ClipboardList,
  Gauge,
  Headset,
  LayoutDashboard,
  LifeBuoy,
  LogOut,
  ScrollText,
  Settings2,
  ShieldCheck,
  Timer,
  Users,
} from 'lucide-react'
import { useAuth } from '@/lib/auth'
import { ADMIN_ROLES, roleCodes, roleLabel, STAFF_ROLES } from '@/lib/roles'
import { api } from '@/lib/api'
import { Avatar } from '@/components/shared'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useQuery } from '@tanstack/react-query'
import type { Tenant } from '@/lib/types'

interface NavItem {
  to: string
  label: string
  icon: React.ElementType
  end?: boolean
}

function navFor(_pathname: string, userRoles: string[]): NavItem[] {
  const isAdminUser = userRoles.some((r) => ADMIN_ROLES.includes(r as never))
  const isStaffUser = userRoles.some((r) => STAFF_ROLES.includes(r as never))
  if (isAdminUser) {
    return [
      { to: '/admin/overview', label: 'Overview', icon: LayoutDashboard },
      { to: '/admin/analytics', label: 'Analytics', icon: BarChart3 },
      { to: '/admin/users', label: 'User Management', icon: Users },
      { to: '/admin/agents', label: 'Agent Management', icon: Headset },
      { to: '/admin/departments', label: 'Departments', icon: Building2 },
      { to: '/admin/sla', label: 'SLA Reports', icon: Timer },
      { to: '/admin/escalations', label: 'Escalations', icon: ShieldCheck },
      { to: '/admin/audit-logs', label: 'Audit Logs', icon: ScrollText },
    ]
  }
  if (isStaffUser) {
    const items: NavItem[] = [
      { to: '/workspace/dashboard', label: 'Dashboard', icon: LayoutDashboard },
      { to: '/workspace/assigned', label: 'Assigned', icon: ClipboardList },
      { to: '/workspace/queue', label: 'Team Queue', icon: Users },
      { to: '/workspace/sla', label: 'SLA Monitor', icon: Gauge },
    ]
    if (userRoles.includes('team_leader')) {
      items.push({ to: '/admin/analytics', label: 'Analytics', icon: BarChart3 })
    }
    return items
  }
  return [
    { to: '/portal/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/portal/inquiries', label: 'My Inquiries', icon: ClipboardList },
    { to: '/portal/inquiries/new', label: 'New Inquiry', icon: LifeBuoy },
    { to: '/portal/profile', label: 'Profile', icon: Settings2 },
  ]
}

export function AppShell() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const { data: tenant } = useQuery({
    queryKey: ['tenant-current'],
    queryFn: async () => (await api.get<Tenant>('/tenants/current/')).data,
    retry: false,
    staleTime: 60_000,
  })

  const roles = roleCodes(user)
  const nav = navFor(location.pathname, roles)

  const handleLogout = async () => {
    await logout()
    navigate('/login', { replace: true })
  }

  return (
    <div className="flex min-h-screen bg-muted/30">
      {/* Sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 flex w-64 flex-col border-r bg-card">
        <div className="flex h-14 items-center gap-2 border-b px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <LifeBuoy className="h-4.5 w-4.5" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-bold">InquiryDesk</p>
            <p className="truncate text-xs text-muted-foreground">
              {tenant?.name ?? 'Workspace'}
            </p>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-primary/10 text-primary'
                    : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                )
              }
            >
              <item.icon className="h-4 w-4" />
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="border-t p-3">
          <div className="flex items-center gap-3 rounded-md px-2 py-2">
            <Avatar name={user?.full_name} email={user?.email} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{user?.full_name || user?.email}</p>
              <div className="flex flex-wrap gap-1">
                {roles.slice(0, 2).map((r) => (
                  <Badge key={r} variant="secondary" className="px-1.5 py-0 text-[10px]">
                    {roleLabel(r)}
                  </Badge>
                ))}
              </div>
            </div>
            <Button variant="ghost" size="icon" onClick={handleLogout} title="Sign out">
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </div>
      </aside>

      {/* Main */}
      <main className="ml-64 flex-1">
        <div className="mx-auto max-w-7xl px-6 py-8">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
