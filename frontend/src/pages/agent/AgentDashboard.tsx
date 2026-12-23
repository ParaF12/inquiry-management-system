import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, ClipboardList, Timer } from 'lucide-react'
import { useAuth } from '@/lib/auth'
import { useAgentProfiles, useInquiries, useSLAInstances, useSLAReport } from '@/lib/hooks'
import { ErrorState, formatRelative, PageHeader, StatCard, StatusBadge, TableSkeleton } from '@/components/shared'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'

export function AgentDashboard() {
  const { user } = useAuth()
  const myId = user?.id

  const assigned = useInquiries({ assigned_agent: myId, page_size: 100 }, !!myId)
  const queue = useInquiries({ page_size: 100 })
  const slaInstances = useSLAInstances()
  const slaReport = useSLAReport()
  const profiles = useAgentProfiles()

  const myRows = assigned.data?.results ?? []
  const myOpen = myRows.filter((i) => !['resolved', 'closed'].includes(i.status))
  const breached = (slaInstances.data ?? []).filter((s) => s.status === 'breached').length
  const overdue = (slaInstances.data ?? []).filter(
    (s) =>
      s.status === 'active' &&
      ((s.first_response_due_at && new Date(s.first_response_due_at) < new Date() && !s.first_responded_at) ||
        (s.resolution_due_at && new Date(s.resolution_due_at) < new Date() && !s.resolved_at)),
  ).length

  const unassigned = (queue.data?.results ?? []).filter((i) => !i.assigned_agent && !['resolved', 'closed'].includes(i.status))

  return (
    <div className="space-y-6">
      <PageHeader
        title="Agent Dashboard"
        description={`Welcome back${user?.full_name ? `, ${user.full_name}` : ''}. Here's your workload.`}
        actions={
          <Button variant="outline" asChild>
            <Link to="/workspace/queue">View team queue</Link>
          </Button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="My open inquiries" value={myOpen.length} icon={<ClipboardList className="h-5 w-5" />} />
        <StatCard label="My total" value={assigned.data?.count ?? '—'} icon={<CheckCircle2 className="h-5 w-5" />} />
        <StatCard label="Unassigned in queue" value={unassigned.length} icon={<Timer className="h-5 w-5" />} />
        <StatCard
          label="SLA breaches"
          value={breached}
          hint={overdue ? `${overdue} currently overdue` : undefined}
          icon={<AlertTriangle className="h-5 w-5" />}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-base">My assigned inquiries</CardTitle>
            <Button variant="ghost" size="sm" asChild>
              <Link to="/workspace/assigned">View all</Link>
            </Button>
          </CardHeader>
          <CardContent className="p-0">
            {assigned.isLoading ? (
              <TableSkeleton rows={4} cols={4} />
            ) : assigned.error ? (
              <ErrorState message={apiErrorMessage(assigned.error)} />
            ) : myOpen.length === 0 ? (
              <p className="p-6 text-sm text-muted-foreground">No open inquiries assigned to you.</p>
            ) : (
              <Table>
                <TableBody>
                  {myOpen.slice(0, 6).map((inq) => (
                    <TableRow key={inq.id}>
                      <TableCell className="font-mono text-xs">{inq.ticket_number}</TableCell>
                      <TableCell className="max-w-[200px] truncate">
                        <Link to={`/workspace/inquiries/${inq.id}`} className="font-medium text-primary hover:underline">
                          {inq.subject}
                        </Link>
                      </TableCell>
                      <TableCell><StatusBadge status={inq.status} /></TableCell>
                      <TableCell className="text-xs text-muted-foreground">{formatRelative(inq.updated_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">SLA snapshot</CardTitle>
          </CardHeader>
          <CardContent>
            {slaReport.isLoading ? (
              <TableSkeleton rows={3} cols={2} />
            ) : slaReport.error ? (
              <ErrorState message={apiErrorMessage(slaReport.error)} />
            ) : slaReport.data ? (
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div><p className="text-muted-foreground">Met rate</p><p className="text-xl font-bold">{slaReport.data.met_rate}%</p></div>
                <div><p className="text-muted-foreground">Breach rate</p><p className="text-xl font-bold text-destructive">{slaReport.data.breach_rate}%</p></div>
                <div><p className="text-muted-foreground">Active clocks</p><p className="text-xl font-bold">{slaReport.data.active}</p></div>
                <div><p className="text-muted-foreground">Overdue</p><p className="text-xl font-bold text-amber-600">{slaReport.data.overdue}</p></div>
              </div>
            ) : null}
            <Button variant="outline" size="sm" className="mt-4" asChild>
              <Link to="/workspace/sla">Open SLA monitor</Link>
            </Button>
          </CardContent>
        </Card>
      </div>

      {profiles.data && profiles.data.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">My agent profile</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-6 text-sm">
            {profiles.data.filter((p) => p.user.id === myId).map((p) => (
              <div key={p.id} className="space-y-1">
                <p><span className="text-muted-foreground">Status:</span> {p.status}</p>
                <p><span className="text-muted-foreground">Workload:</span> {p.current_workload} / {p.max_concurrent_inquiries}</p>
                <p><span className="text-muted-foreground">Auto-assign:</span> {p.accepts_auto_assignment ? 'Yes' : 'No'}</p>
                <p><span className="text-muted-foreground">Skills:</span> {p.skills.length}</p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
