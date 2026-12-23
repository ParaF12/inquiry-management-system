import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { useAgentProfiles, useInquiries } from '@/lib/hooks'
import { EmptyState, ErrorState, formatRelative, PageHeader, PriorityBadge, StatusBadge, TableSkeleton } from '@/components/shared'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select, SelectItem } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'
import { isManagerOrAdmin } from '@/lib/roles'

const ACTIVE_STATUSES = ['new', 'open', 'pending', 'on_hold', 'escalated']

export function TeamQueuePage() {
  const { user } = useAuth()
  const canAssign = isManagerOrAdmin(user)
  const [status, setStatus] = useState('')
  const [agentFilter, setAgentFilter] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchInput), 400)
    return () => clearTimeout(t)
  }, [searchInput])

  const query = useInquiries({
    page_size: 100,
    status: status || undefined,
    assigned_agent: agentFilter || undefined,
    search: search || undefined,
  })

  const { data: profiles } = useAgentProfiles()
  const rows = query.data?.results ?? []

  return (
    <div>
      <PageHeader
        title="Team Queue"
        description="All active inquiries across the tenant. Leads and managers can assign work."
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44">
          <SelectItem value="">Active only</SelectItem>
          {ACTIVE_STATUSES.map((s) => (
            <SelectItem key={s} value={s}>{s.replace('_', ' ')}</SelectItem>
          ))}
          <SelectItem value="resolved">resolved</SelectItem>
          <SelectItem value="closed">closed</SelectItem>
        </Select>
        <Select value={agentFilter} onChange={(e) => setAgentFilter(e.target.value)} className="w-52">
          <SelectItem value="">All agents</SelectItem>
          {(profiles ?? []).map((p) => (
            <SelectItem key={p.id} value={p.user.id}>
              {p.display_name || p.user.full_name || p.user.email}
            </SelectItem>
          ))}
        </Select>
        <input
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          placeholder="Search…"
          className="h-9 w-64 rounded-md border border-input bg-transparent px-3 text-sm"
        />
      </div>

      {query.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={6} cols={6} /></CardContent></Card>
      ) : query.error ? (
        <ErrorState message={apiErrorMessage(query.error)} onRetry={() => query.refetch()} />
      ) : rows.length === 0 ? (
        <Card><EmptyState title="Queue is clear" description="No inquiries match the current filters." /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Ticket</TableHead>
                <TableHead>Subject</TableHead>
                <TableHead>Customer</TableHead>
                <TableHead>Priority</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Agent</TableHead>
                <TableHead>Updated</TableHead>
                {canAssign && <TableHead />}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((inq) => (
                <TableRow key={inq.id}>
                  <TableCell className="font-mono text-xs">{inq.ticket_number}</TableCell>
                  <TableCell className="max-w-[240px]">
                    <Link to={`/workspace/inquiries/${inq.id}`} className="font-medium text-primary hover:underline">
                      {inq.subject}
                    </Link>
                  </TableCell>
                  <TableCell className="text-sm">{inq.customer?.name ?? '—'}</TableCell>
                  <TableCell><PriorityBadge priority={inq.priority} /></TableCell>
                  <TableCell><StatusBadge status={inq.status} /></TableCell>
                  <TableCell className="text-sm">
                    {inq.assigned_agent?.full_name || inq.assigned_agent?.email || (
                      <span className="text-muted-foreground">Unassigned</span>
                    )}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatRelative(inq.updated_at)}</TableCell>
                  {canAssign && (
                    <TableCell>
                      <Button variant="outline" size="sm" asChild>
                        <Link to={`/workspace/inquiries/${inq.id}`}>Manage</Link>
                      </Button>
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  )
}
