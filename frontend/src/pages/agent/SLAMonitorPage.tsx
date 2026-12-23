import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useSLAInstances, useSLAReport } from '@/lib/hooks'
import { ErrorState, formatDate, formatMinutes, PageHeader, SLABadge, StatCard, TableSkeleton } from '@/components/shared'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Select, SelectItem } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'
import { AlertTriangle, CheckCircle2, Timer } from 'lucide-react'

export function SLAMonitorPage() {
  const report = useSLAReport()
  const instances = useSLAInstances()
  const [filter, setFilter] = useState('')

  const rows = (instances.data ?? []).filter((i) => !filter || i.status === filter)
  const r = report.data

  return (
    <div className="space-y-6">
      <PageHeader title="SLA Monitoring" description="Live service-level clocks and breach status." />

      {report.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"><TableSkeleton rows={2} cols={2} /></div>
      ) : report.error ? (
        <ErrorState message={apiErrorMessage(report.error)} onRetry={() => report.refetch()} />
      ) : r ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Met rate" value={`${r.met_rate}%`} hint={`${r.met} of ${r.total} met`} icon={<CheckCircle2 className="h-5 w-5" />} />
          <StatCard label="Breach rate" value={`${r.breach_rate}%`} hint={`${r.breached} breached`} icon={<AlertTriangle className="h-5 w-5" />} />
          <StatCard label="Active clocks" value={r.active} hint={`${r.paused} paused`} icon={<Timer className="h-5 w-5" />} />
          <StatCard
            label="Avg resolution"
            value={formatMinutes(r.avg_resolution_minutes)}
            hint={`FR breaches: ${r.first_response_breach_rate}%`}
          />
        </div>
      ) : null}

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">SLA instances</CardTitle>
          <Select value={filter} onChange={(e) => setFilter(e.target.value)} className="w-40">
            <SelectItem value="">All statuses</SelectItem>
            {['active', 'paused', 'met', 'breached', 'cancelled'].map((s) => (
              <SelectItem key={s} value={s}>{s}</SelectItem>
            ))}
          </Select>
        </CardHeader>
        <CardContent className="p-0">
          {instances.isLoading ? (
            <TableSkeleton rows={6} cols={6} />
          ) : instances.error ? (
            <ErrorState message={apiErrorMessage(instances.error)} onRetry={() => instances.refetch()} />
          ) : rows.length === 0 ? (
            <p className="p-6 text-sm text-muted-foreground">No SLA instances found.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ticket</TableHead>
                  <TableHead>Subject</TableHead>
                  <TableHead>Policy</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>First response due</TableHead>
                  <TableHead>Resolution due</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell className="font-mono text-xs">
                      <Link to={`/workspace/inquiries/${i.inquiry.id}`} className="text-primary hover:underline">
                        {i.inquiry.ticket_number}
                      </Link>
                    </TableCell>
                    <TableCell className="max-w-[220px] truncate text-sm">{i.inquiry.subject}</TableCell>
                    <TableCell className="text-sm">{i.policy?.name ?? '—'}</TableCell>
                    <TableCell><SLABadge status={i.status} /></TableCell>
                    <TableCell className="text-xs">
                      {formatDate(i.first_response_due_at)}
                      {i.first_response_breached && <span className="ml-1 text-destructive">⚠</span>}
                    </TableCell>
                    <TableCell className="text-xs">
                      {formatDate(i.resolution_due_at)}
                      {i.resolution_breached && <span className="ml-1 text-destructive">⚠</span>}
                    </TableCell>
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
