import { useState } from 'react'
import { useCreateEscalationRule, useEscalationRules, useInquiryPriorities, useSLAPolicies, useUsers } from '@/lib/hooks'
import { apiErrorMessage } from '@/lib/api'
import { EmptyState, ErrorState, formatDate, PageHeader, TableSkeleton } from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectItem } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

const TRIGGERS = [
  { value: 'warning', label: 'Warning threshold reached' },
  { value: 'first_response_breach', label: 'First response breached' },
  { value: 'resolution_breach', label: 'Resolution breached' },
]
const ACTIONS = [
  { value: 'notify', label: 'Notify (emit event)' },
  { value: 'escalate_status', label: 'Move inquiry to Escalated' },
  { value: 'reassign', label: 'Reassign to another agent' },
  { value: 'raise_priority', label: 'Raise the inquiry priority' },
]

export function EscalationManagementPage() {
  const rules = useEscalationRules()
  const policies = useSLAPolicies()
  const priorities = useInquiryPriorities()
  const users = useUsers()
  const create = useCreateEscalationRule()
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [form, setForm] = useState({
    policy: '',
    name: '',
    trigger: 'resolution_breach',
    order: 1,
    action: 'notify',
    escalate_to: '',
    target_priority: '',
  })

  const policyName = (p?: string | { id: string; name: string } | null) =>
    typeof p === 'object' && p ? p.name : '—'

  const submit = () => {
    setError(null)
    create.mutate(
      {
        policy: form.policy || null,
        name: form.name || undefined,
        trigger: form.trigger,
        order: Number(form.order),
        action: form.action,
        escalate_to: form.action === 'reassign' ? form.escalate_to || null : null,
        target_priority: form.action === 'raise_priority' ? form.target_priority || null : null,
        is_active: true,
      },
      {
        onSuccess: () => {
          setOpen(false)
          setForm({ policy: '', name: '', trigger: 'resolution_breach', order: 1, action: 'notify', escalate_to: '', target_priority: '' })
        },
        onError: (e) => setError(apiErrorMessage(e)),
      },
    )
  }

  return (
    <div>
      <PageHeader
        title="Escalation Management"
        description="Ordered rules that react when SLA warning/breach thresholds fire."
        actions={<Button onClick={() => setOpen(true)}>New rule</Button>}
      />

      {rules.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={4} cols={6} /></CardContent></Card>
      ) : rules.error ? (
        <ErrorState message={apiErrorMessage(rules.error)} onRetry={() => rules.refetch()} />
      ) : (rules.data ?? []).length === 0 ? (
        <Card><EmptyState title="No escalation rules" description="Create a rule to react to SLA warnings and breaches." /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Order</TableHead>
                <TableHead>Name</TableHead>
                <TableHead>Policy</TableHead>
                <TableHead>Trigger</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Created</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(rules.data ?? []).map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="text-sm">{r.order}</TableCell>
                  <TableCell className="font-medium">{r.name || '—'}</TableCell>
                  <TableCell className="text-sm">{policyName(r.policy)}</TableCell>
                  <TableCell className="text-sm">{TRIGGERS.find((t) => t.value === r.trigger)?.label ?? r.trigger}</TableCell>
                  <TableCell className="text-sm">{ACTIONS.find((a) => a.value === r.action)?.label ?? r.action}</TableCell>
                  <TableCell>
                    <Badge variant={r.is_active ? 'success' : 'secondary'}>{r.is_active ? 'Active' : 'Inactive'}</Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(r.created_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New escalation rule</DialogTitle>
            <DialogDescription>Rules fire in order when the selected trigger occurs on a policy.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
            <div className="space-y-1.5">
              <Label>SLA policy</Label>
              <Select value={form.policy} onChange={(e) => setForm({ ...form, policy: e.target.value })}>
                <SelectItem value="">Tenant default / all policies</SelectItem>
                {(policies.data ?? []).map((p) => (
                  <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>Name</Label>
              <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Page team lead on breach" />
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div className="space-y-1.5">
                <Label>Trigger</Label>
                <Select value={form.trigger} onChange={(e) => setForm({ ...form, trigger: e.target.value })}>
                  {TRIGGERS.map((t) => <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>)}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label>Order</Label>
                <Input type="number" min={1} value={form.order} onChange={(e) => setForm({ ...form, order: Number(e.target.value) })} />
              </div>
              <div className="space-y-1.5">
                <Label>Action</Label>
                <Select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })}>
                  {ACTIONS.map((a) => <SelectItem key={a.value} value={a.value}>{a.label}</SelectItem>)}
                </Select>
              </div>
            </div>
            {form.action === 'reassign' && (
              <div className="space-y-1.5">
                <Label>Reassign to *</Label>
                <Select value={form.escalate_to} onChange={(e) => setForm({ ...form, escalate_to: e.target.value })}>
                  <SelectItem value="">Select agent…</SelectItem>
                  {(users.data ?? []).map((u) => (
                    <SelectItem key={u.id} value={u.id}>{u.full_name || u.email}</SelectItem>
                  ))}
                </Select>
              </div>
            )}
            {form.action === 'raise_priority' && (
              <div className="space-y-1.5">
                <Label>Target priority *</Label>
                <Select value={form.target_priority} onChange={(e) => setForm({ ...form, target_priority: e.target.value })}>
                  <SelectItem value="">Select priority…</SelectItem>
                  {(priorities.data ?? []).map((p) => (
                    <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>
                  ))}
                </Select>
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={submit} disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create rule'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
