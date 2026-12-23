import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useInquiries, useSLAReport } from '@/lib/hooks'
import { ErrorState, PageHeader, TableSkeleton } from '@/components/shared'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { apiErrorMessage } from '@/lib/api'

const COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#64748b', '#0ea5e9']

export function AdminAnalytics() {
  const inquiries = useInquiries({ page_size: 100 })
  const sla = useSLAReport()
  const [days, setDays] = useState(30)

  const rows = useMemo(() => inquiries.data?.results ?? [], [inquiries.data])

  const byStatus = useMemo(() => {
    const map = new Map<string, number>()
    rows.forEach((i) => map.set(i.status, (map.get(i.status) ?? 0) + 1))
    return [...map.entries()].map(([name, value]) => ({ name: name.replace('_', ' '), value }))
  }, [rows])

  const byPriority = useMemo(() => {
    const map = new Map<string, number>()
    rows.forEach((i) => {
      const name = i.priority?.name ?? 'Unspecified'
      map.set(name, (map.get(name) ?? 0) + 1)
    })
    return [...map.entries()].map(([name, value]) => ({ name, value }))
  }, [rows])

  const byCategory = useMemo(() => {
    const map = new Map<string, number>()
    rows.forEach((i) => {
      const name = i.category?.name ?? 'Uncategorized'
      map.set(name, (map.get(name) ?? 0) + 1)
    })
    return [...map.entries()]
      .map(([name, value]) => ({ name, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 8)
  }, [rows])

  const trend = useMemo(() => {
    const cutoff = Date.now() - days * 86400000
    const buckets = new Map<string, { created: number; resolved: number }>()
    for (let d = days - 1; d >= 0; d--) {
      const date = new Date(Date.now() - d * 86400000)
      buckets.set(date.toISOString().slice(0, 10), { created: 0, resolved: 0 })
    }
    rows.forEach((i) => {
      const c = i.created_at.slice(0, 10)
      if (buckets.has(c)) buckets.get(c)!.created += 1
      if (i.resolved_at) {
        const r = i.resolved_at.slice(0, 10)
        if (buckets.has(r)) buckets.get(r)!.resolved += 1
      }
    })
    void cutoff
    return [...buckets.entries()].map(([date, v]) => ({ date: date.slice(5), ...v }))
  }, [rows, days])

  if (inquiries.isLoading) {
    return (
      <div>
        <PageHeader title="Inquiry Analytics" />
        <TableSkeleton rows={8} cols={4} />
      </div>
    )
  }
  if (inquiries.error) {
    return <ErrorState message={apiErrorMessage(inquiries.error)} onRetry={() => inquiries.refetch()} />
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Inquiry Analytics"
        description="Volume, mix and resolution trends across the tenant."
        actions={
          <div className="flex gap-1">
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                onClick={() => setDays(d)}
                className={`rounded-md px-3 py-1.5 text-sm ${days === d ? 'bg-primary text-primary-foreground' : 'bg-secondary text-secondary-foreground'}`}
              >
                {d}d
              </button>
            ))}
          </div>
        }
      />

      {rows.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-sm text-muted-foreground">
          No inquiry data yet — charts will appear once inquiries exist.
        </CardContent></Card>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard title="By status" description="Current distribution">
              <ResponsiveContainer width="100%" height={260}>
                <PieChart>
                  <Pie data={byStatus} dataKey="value" nameKey="name" outerRadius={90} label>
                    {byStatus.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Tooltip />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard title="By priority" description="Ticket priority mix">
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={byPriority}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" fontSize={12} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="value" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard title="Created vs resolved" description={`Last ${days} days`}>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={trend}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="date" fontSize={11} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="created" name="Created" fill="#3b82f6" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="resolved" name="Resolved" fill="#10b981" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard title="By category" description="Top categories">
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={byCategory} layout="vertical">
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis type="number" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={110} fontSize={12} />
                  <Tooltip />
                  <Bar dataKey="value" fill="#8b5cf6" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>
        </>
      )}

      {sla.data && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">SLA performance</CardTitle>
            <CardDescription>Live SLA metrics for the tenant.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <Metric label="Met rate" value={`${sla.data.met_rate}%`} />
            <Metric label="Breach rate" value={`${sla.data.breach_rate}%`} />
            <Metric label="First-response breaches" value={`${sla.data.first_response_breach_rate}%`} />
            <Metric label="Avg resolution" value={`${Math.round(sla.data.avg_resolution_minutes / 60)}h`} />
            <Metric label="Total clocks" value={sla.data.total} />
            <Metric label="Breached" value={sla.data.breached} />
            <Metric label="Warnings sent" value={sla.data.warning_sent} />
            <Metric label="Avg first response" value={`${Math.round(sla.data.avg_first_response_minutes)}m`} />
          </CardContent>
        </Card>
      )}

      <p className="text-xs text-muted-foreground">
        Drill into individual inquiries from the{' '}
        <Link to="/admin/users" className="text-primary hover:underline">team views</Link>.
      </p>
    </div>
  )
}

function ChartCard({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

function Metric({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <p className="text-muted-foreground">{label}</p>
      <p className="text-lg font-semibold">{value}</p>
    </div>
  )
}
