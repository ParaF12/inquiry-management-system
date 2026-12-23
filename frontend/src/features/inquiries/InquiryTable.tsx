import { Link } from 'react-router-dom'
import type { Inquiry } from '@/lib/types'
import { EmptyState, ErrorState, formatDate, formatRelative, PriorityBadge, StatusBadge, TableSkeleton } from '@/components/shared'
import { Card, CardContent } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'
import type { UseQueryResult } from '@tanstack/react-query'
import type { Paginated } from '@/lib/types'

export function InquiryTable({
  query,
  detailBase,
  showCustomer = false,
  showAgent = false,
  emptyTitle,
  emptyDescription,
}: {
  query: UseQueryResult<Paginated<Inquiry>>
  detailBase: string
  showCustomer?: boolean
  showAgent?: boolean
  emptyTitle?: string
  emptyDescription?: string
}) {
  const { data, isLoading, error, refetch } = query

  if (isLoading) {
    return (
      <Card>
        <CardContent className="p-0">
          <TableSkeleton rows={6} cols={6} />
        </CardContent>
      </Card>
    )
  }
  if (error) {
    return <ErrorState message={apiErrorMessage(error)} onRetry={() => refetch()} />
  }
  const rows = data?.results ?? []
  if (rows.length === 0) {
    return (
      <Card>
        <EmptyState title={emptyTitle ?? 'No inquiries found'} description={emptyDescription} />
      </Card>
    )
  }

  return (
    <Card>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Ticket</TableHead>
            <TableHead>Subject</TableHead>
            {showCustomer && <TableHead>Customer</TableHead>}
            <TableHead>Priority</TableHead>
            <TableHead>Status</TableHead>
            {showAgent && <TableHead>Agent</TableHead>}
            <TableHead>Updated</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((inq) => (
            <TableRow key={inq.id}>
              <TableCell className="font-mono text-xs">{inq.ticket_number}</TableCell>
              <TableCell className="max-w-[280px]">
                <Link
                  to={`${detailBase}/${inq.id}`}
                  className="font-medium text-primary hover:underline"
                >
                  {inq.subject}
                </Link>
                <p className="truncate text-xs text-muted-foreground">
                  {inq.category?.name}
                </p>
              </TableCell>
              {showCustomer && (
                <TableCell className="text-sm">{inq.customer?.name ?? '—'}</TableCell>
              )}
              <TableCell>
                <PriorityBadge priority={inq.priority} />
              </TableCell>
              <TableCell>
                <StatusBadge status={inq.status} />
              </TableCell>
              {showAgent && (
                <TableCell className="text-sm">
                  {inq.assigned_agent?.full_name || inq.assigned_agent?.email || (
                    <span className="text-muted-foreground">Unassigned</span>
                  )}
                </TableCell>
              )}
              <TableCell className="text-xs text-muted-foreground" title={formatDate(inq.updated_at)}>
                {formatRelative(inq.updated_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {data && data.count > rows.length && (
        <div className="border-t p-3 text-center text-xs text-muted-foreground">
          Showing {rows.length} of {data.count} — use filters or search to narrow results.
        </div>
      )}
    </Card>
  )
}

export function InquiryFiltersBar({
  status,
  onStatus,
  search,
  onSearch,
  extra,
}: {
  status?: string
  onStatus?: (v: string) => void
  search?: string
  onSearch?: (v: string) => void
  extra?: React.ReactNode
}) {
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      {onStatus && (
        <select
          value={status ?? ''}
          onChange={(e) => onStatus(e.target.value)}
          className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
        >
          <option value="">All statuses</option>
          {['new', 'open', 'pending', 'on_hold', 'escalated', 'resolved', 'closed'].map((s) => (
            <option key={s} value={s}>
              {s.replace('_', ' ')}
            </option>
          ))}
        </select>
      )}
      {onSearch && (
        <input
          value={search ?? ''}
          onChange={(e) => onSearch(e.target.value)}
          placeholder="Search ticket, subject, customer…"
          className="h-9 w-72 rounded-md border border-input bg-transparent px-3 text-sm"
        />
      )}
      {extra}
    </div>
  )
}
