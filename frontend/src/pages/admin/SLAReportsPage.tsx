import { AlertTriangle, CheckCircle2, Clock, Timer, TrendingDown } from 'lucide-react'
import { useSLAInstances, useSLAReport } from '@/lib/hooks'
import { ErrorState, formatDate, formatMinutes, PageHeader, SLABadge, StatCard, TableSkeleton } from '@/components/shared'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'
import { Link } from 'react-router-dom'

export function SLAReportsPage() {
  const report = useSLAReport()
  const instances = useSLAInstances()
  const r = report.data

  const breached = (instances.data ?? []).filter((i) => i.status === 'breached').slice(0, 10)

  return (
    <div className="space-y-6">
      <PageHeader title="SLA Reports" description="Service-level agreement performance across the tenant." />

      {report.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"><TableSkeleton rows={2} cols={2} /></div>
      ) : report.error ? (
        <ErrorState message={apiErrorMessage(report.error)} onRetry={() => report.refetch()} />
      ) : r ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Total clocks" value={r.total} hint={`${r.active} active · ${r.paused} paused`} icon={<Timer className="h-5 w-5" />} />
            <StatCard label="Met" value={r.met} hint={`${r.met_rate}% met rate`} icon={<CheckCircle2 className="h-5 w-5" />} />
            <StatCard label="Breached" value={r.breached} hint={`${r.breach_rate}% breach rate`} icon={<AlertTriangle className="h-5 w-5" />} />
            <StatCard label="Overdue now" value={r.overdue} icon={<Clock className="h-5 w-5" />} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="First-response breaches" value={r.first_response_breached} hint={`${r.first_response_breach_rate}%`} icon={<TrendingDown className="h-5 w-5" />} />
            <StatCard label="Resolution breaches" value={r.resolution_breached} />
            <StatCard label="Warnings sent" value={r.warning_sent} />
            <StatCard label="Avg first response" value={formatMinutes(r.avg_first_response_minutes)} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <StatCard label="Avg resolution time" value={formatMinutes(r.avg_resolution_minutes)} />
            <StatCard label="Cancelled" value={r.cancelled} />
          </div>
        </>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Recent breaches</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {instances.isLoading ? (
            <TableSkeleton rows={4} cols={4} />
          ) : breached.length === 0 ? (
            <p className="p-6 text-sm text-muted-foreground">No breached SLA instances.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ticket</TableHead>
                  <TableHead>Subject</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Breached at</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {breached.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell className="font-mono text-xs">
                      <Link to={`/workspace/inquiries/${i.inquiry.id}`} className="text-primary hover:underline">
                        {i.inquiry.ticket_number}
                      </Link>
                    </TableCell>
                    <TableCell className="max-w-[240px] truncate text-sm">{i.inquiry.subject}</TableCell>
                    <TableCell><SLABadge status={i.status} /></TableCell>
                    <TableCell className="text-xs text-muted-foreground">{formatDate(i.breached_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
