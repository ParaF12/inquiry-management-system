import { useState } from 'react'
import { useAuditLogs } from '@/lib/hooks'
import { EmptyState, ErrorState, formatDate, PageHeader, TableSkeleton } from '@/components/shared'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { Select, SelectItem } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'

export function AuditLogsPage() {
  const logs = useAuditLogs()
  const [category, setCategory] = useState('')

  const rows = (logs.data?.results ?? []).filter((l) => !category || l.category === category)

  return (
    <div>
      <PageHeader title="Audit Logs" description="Tenant-wide activity: status changes and assignments." />
      <div className="mb-4">
        <Select value={category} onChange={(e) => setCategory(e.target.value)} className="w-56">
          <SelectItem value="">All activity</SelectItem>
          <SelectItem value="status_change">Status changes</SelectItem>
          <SelectItem value="assignment">Assignments</SelectItem>
        </Select>
      </div>

      {logs.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={8} cols={5} /></CardContent></Card>
      ) : logs.error ? (
        <ErrorState message={apiErrorMessage(logs.error)} onRetry={() => logs.refetch()} />
      ) : rows.length === 0 ? (
        <Card><EmptyState title="No audit entries" description="Activity will appear here as inquiries change." /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Actor</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Object</TableHead>
                <TableHead>Summary</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((l) => (
                <TableRow key={l.id}>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                    {formatDate(l.occurred_at)}
                  </TableCell>
                  <TableCell className="text-sm">
                    {l.actor?.full_name || l.actor?.email || 'System'}
                  </TableCell>
                  <TableCell>
                    <Badge variant={l.category === 'assignment' ? 'secondary' : 'default'}>
                      {l.category === 'assignment' ? 'assignment' : 'status'}
                    </Badge>
                  </TableCell>
                  <TableCell className="font-mono text-xs">{l.object_type} {l.object_id.slice(0, 8)}</TableCell>
                  <TableCell className="max-w-[320px] text-sm">{l.summary}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  )
}
