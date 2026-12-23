import { Link } from 'react-router-dom'
import { AlertTriangle, BarChart3, CheckCircle2, ClipboardList, Timer, Users } from 'lucide-react'
import { useInquiries, useSLAInstances, useSLAReport, useUsers } from '@/lib/hooks'
import { ErrorState, formatRelative, PageHeader, StatCard, StatusBadge, TableSkeleton } from '@/components/shared'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'

export function AdminOverview() {
  const inquiries = useInquiries({ page_size: 100 })
  const sla = useSLAReport()
  const instances = useSLAInstances()
  const users = useUsers()

  const rows = inquiries.data?.results ?? []
  const active = rows.filter((i) => !['resolved', 'closed'].includes(i.status)).length
  const breached = (instances.data ?? []).filter((i) => i.status === 'breached').length

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description="Tenant-wide inquiry, SLA and team health at a glance."
        actions={
          <Button variant="outline" asChild>
            <Link to="/admin/analytics">Open analytics</Link>
          </Button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Total inquiries" value={inquiries.data?.count ?? '—'} icon={<ClipboardList className="h-5 w-5" />} />
        <StatCard label="Active" value={active} hint="Not resolved/closed" icon={<BarChart3 className="h-5 w-5" />} />
        <StatCard label="SLA met rate" value={sla.data ? `${sla.data.met_rate}%` : '—'} icon={<CheckCircle2 className="h-5 w-5" />} />
        <StatCard label="Breached SLA" value={breached} hint={sla.data ? `${sla.data.overdue} overdue` : undefined} icon={<AlertTriangle className="h-5 w-5" />} />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Users" value={users.data?.length ?? '—'} icon={<Users className="h-5 w-5" />} />
        <StatCard label="Agents" value={(users.data ?? []).filter((u) => u.is_staff).length} />
        <StatCard label="Avg resolution" value={sla.data ? `${Math.round(sla.data.avg_resolution_minutes / 60)}h` : '—'} />
        <StatCard label="First-response breaches" value={sla.data?.first_response_breached ?? '—'} />
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">Recent inquiries</CardTitle>
          <Button variant="ghost" size="sm" asChild>
            <Link to="/admin/analytics">Analytics</Link>
          </Button>
        </CardHeader>
        <CardContent className="p-0">
          {inquiries.isLoading ? (
            <TableSkeleton rows={5} cols={5} />
          ) : inquiries.error ? (
            <ErrorState message={apiErrorMessage(inquiries.error)} />
          ) : rows.length === 0 ? (
            <p className="p-6 text-sm text-muted-foreground">No inquiries yet.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ticket</TableHead>
                  <TableHead>Subject</TableHead>
                  <TableHead>Customer</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Agent</TableHead>
                  <TableHead>Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.slice(0, 8).map((inq) => (
                  <TableRow key={inq.id}>
                    <TableCell className="font-mono text-xs">{inq.ticket_number}</TableCell>
                    <TableCell className="max-w-[240px] truncate font-medium">{inq.subject}</TableCell>
                    <TableCell className="text-sm">{inq.customer?.name ?? '—'}</TableCell>
                    <TableCell><StatusBadge status={inq.status} /></TableCell>
                    <TableCell className="text-sm">{inq.assigned_agent?.full_name ?? '—'}</TableCell>
                    <TableCell className="text-xs text-muted-foreground">{formatRelative(inq.updated_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 sm:grid-cols-3">
        <QuickLink to="/admin/users" icon={<Users className="h-5 w-5" />} label="Manage users & roles" />
        <QuickLink to="/admin/sla" icon={<Timer className="h-5 w-5" />} label="SLA reports" />
        <QuickLink to="/admin/audit-logs" icon={<CheckCircle2 className="h-5 w-5" />} label="Audit logs" />
      </div>
    </div>
  )
}

function QuickLink({ to, icon, label }: { to: string; icon: React.ReactNode; label: string }) {
  return (
    <Link to={to}>
      <Card className="transition-colors hover:bg-accent/50">
        <CardContent className="flex items-center gap-3 p-4">
          <div className="rounded-lg bg-primary/10 p-2 text-primary">{icon}</div>
          <span className="text-sm font-medium">{label}</span>
        </CardContent>
      </Card>
    </Link>
  )
}
