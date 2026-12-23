import type { ReactNode } from 'react'
import { AlertCircle, Inbox, Loader2 } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { InquiryStatus } from '@/lib/types'

// ---- Page header ------------------------------------------------------------
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        {description && (
          <p className="mt-1 text-sm text-muted-foreground">{description}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  )
}

// ---- Status badges ------------------------------------------------------------
const STATUS_VARIANTS: Record<InquiryStatus, 'default' | 'success' | 'warning' | 'danger' | 'secondary' | 'outline'> = {
  new: 'default',
  open: 'secondary',
  pending: 'warning',
  on_hold: 'outline',
  escalated: 'danger',
  resolved: 'success',
  closed: 'secondary',
}

export function StatusBadge({ status }: { status: string }) {
  const s = status as InquiryStatus
  return (
    <Badge variant={STATUS_VARIANTS[s] ?? 'outline'}>
      {s.replace('_', ' ')}
    </Badge>
  )
}

export function PriorityBadge({ priority }: { priority?: { name: string; level?: number } | null }) {
  if (!priority) return <span className="text-muted-foreground">—</span>
  const level = priority.level ?? 0
  const variant = level >= 4 ? 'danger' : level >= 3 ? 'warning' : level >= 2 ? 'default' : 'secondary'
  return <Badge variant={variant}>{priority.name}</Badge>
}

export function SLABadge({ status }: { status: string }) {
  const map: Record<string, 'default' | 'success' | 'warning' | 'danger' | 'secondary' | 'outline'> = {
    active: 'default',
    paused: 'warning',
    met: 'success',
    breached: 'danger',
    cancelled: 'secondary',
  }
  return <Badge variant={map[status] ?? 'outline'}>{status}</Badge>
}

export function AgentStatusBadge({ status }: { status: string }) {
  const map: Record<string, 'success' | 'warning' | 'secondary' | 'danger'> = {
    available: 'success',
    busy: 'warning',
    away: 'secondary',
    offline: 'secondary',
  }
  return <Badge variant={map[status] ?? 'secondary'}>{status}</Badge>
}

// ---- States --------------------------------------------------------------------
export function LoadingState({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-muted-foreground">
      <Loader2 className="h-5 w-5 animate-spin" />
      <span className="text-sm">{label}</span>
    </div>
  )
}

export function TableSkeleton({ rows = 5, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="space-y-2 p-4">
      {Array.from({ length: rows }).map((_, r) => (
        <div key={r} className="flex gap-3">
          {Array.from({ length: cols }).map((_, c) => (
            <Skeleton key={c} className="h-8 flex-1" />
          ))}
        </div>
      ))}
    </div>
  )
}

export function EmptyState({
  title = 'Nothing here yet',
  description,
  action,
}: {
  title?: string
  description?: string
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
      <Inbox className="h-10 w-10 text-muted-foreground/50" />
      <p className="font-medium">{title}</p>
      {description && <p className="max-w-sm text-sm text-muted-foreground">{description}</p>}
      {action}
    </div>
  )
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-16 text-center">
      <AlertCircle className="h-10 w-10 text-destructive/60" />
      <p className="text-sm text-muted-foreground">{message}</p>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}

// ---- Stat card ------------------------------------------------------------------
export function StatCard({
  label,
  value,
  hint,
  icon,
}: {
  label: string
  value: ReactNode
  hint?: string
  icon?: ReactNode
}) {
  return (
    <Card>
      <CardContent className="flex items-center justify-between p-5">
        <div>
          <p className="text-sm text-muted-foreground">{label}</p>
          <p className="mt-1 text-2xl font-bold">{value}</p>
          {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
        </div>
        {icon && <div className="rounded-lg bg-primary/10 p-2.5 text-primary">{icon}</div>}
      </CardContent>
    </Card>
  )
}

// ---- Formatting helpers ----------------------------------------------------------
export function formatDate(value?: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

export function formatRelative(value?: string | null) {
  if (!value) return '—'
  const diff = Date.now() - new Date(value).getTime()
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  if (days < 30) return `${days}d ago`
  return formatDate(value)
}

export function formatMinutes(minutes?: number | null) {
  if (minutes == null) return '—'
  if (minutes < 60) return `${minutes}m`
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return m ? `${h}h ${m}m` : `${h}h`
}

export function initials(name?: string | null, email?: string | null) {
  const src = name || email || '?'
  return src
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()
}

export function Avatar({ name, email, className }: { name?: string | null; email?: string | null; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary',
        className,
      )}
    >
      {initials(name, email)}
    </span>
  )
}
