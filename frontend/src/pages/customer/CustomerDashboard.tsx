import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { useInquiries } from '@/lib/hooks'
import type { Paginated } from '@/lib/types'
import { EmptyState, ErrorState, formatRelative, PageHeader, PriorityBadge, StatCard, StatusBadge, TableSkeleton } from '@/components/shared'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { apiErrorMessage } from '@/lib/api'
import { ClipboardList, LifeBuoy, CheckCircle2, Clock } from 'lucide-react'

export function CustomerDashboard() {
  // Fetch all inquiries (customers only see their own per backend scoping)
  const all = useInquiries({ page_size: 100 })
  const rows = all.data?.results ?? []

  const total = all.data?.count ?? rows.length
  const open = rows.filter((i) => !['resolved', 'closed'].includes(i.status)).length
  const resolved = rows.filter((i) => ['resolved', 'closed'].includes(i.status)).length
  const recent = [...rows]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .slice(0, 8)

  return (
    <div className="space-y-6">
      <PageHeader
        title="Dashboard"
        description="Track and manage your support inquiries."
        actions={
          <Button asChild>
            <Link to="/portal/inquiries/new">New inquiry</Link>
          </Button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Total inquiries" value={total} icon={<ClipboardList className="h-5 w-5" />} />
        <StatCard label="Open" value={open} hint="Awaiting resolution" icon={<Clock className="h-5 w-5" />} />
        <StatCard label="Resolved / closed" value={resolved} icon={<CheckCircle2 className="h-5 w-5" />} />
        <StatCard label="Categories" value={<CategoryCount />} icon={<LifeBuoy className="h-5 w-5" />} />
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">Recent inquiries</CardTitle>
          <Button variant="ghost" size="sm" asChild>
            <Link to="/portal/inquiries">View all</Link>
          </Button>
        </CardHeader>
        <CardContent className="p-0">
          {all.isLoading ? (
            <TableSkeleton rows={5} cols={5} />
          ) : all.error ? (
            <ErrorState message={apiErrorMessage(all.error)} onRetry={() => all.refetch()} />
          ) : recent.length === 0 ? (
            <EmptyState
              title="No inquiries yet"
              description="When you raise an inquiry it will show up here."
              action={
                <Button asChild size="sm">
                  <Link to="/portal/inquiries/new">Create your first inquiry</Link>
                </Button>
              }
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ticket</TableHead>
                  <TableHead>Subject</TableHead>
                  <TableHead>Priority</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {recent.map((inq) => (
                  <TableRow key={inq.id}>
                    <TableCell className="font-mono text-xs">{inq.ticket_number}</TableCell>
                    <TableCell>
                      <Link to={`/portal/inquiries/${inq.id}`} className="font-medium text-primary hover:underline">
                        {inq.subject}
                      </Link>
                    </TableCell>
                    <TableCell><PriorityBadge priority={inq.priority} /></TableCell>
                    <TableCell><StatusBadge status={inq.status} /></TableCell>
                    <TableCell className="text-xs text-muted-foreground">{formatRelative(inq.updated_at)}</TableCell>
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

function CategoryCount() {
  const { data } = useQuery({
    queryKey: ['inquiry-categories-count'],
    queryFn: async () =>
      (await api.get<Paginated<{ id: string }>>('/inquiry-categories/', { params: { page_size: 100 } })).data.count,
    staleTime: 60_000,
  })
  return <>{data ?? '—'}</>
}
