import { useState } from 'react'
import { useAgentProfiles, useAgentProfileMutations, useAgentSkills, useDepartments, useUsers } from '@/lib/hooks'
import { api, apiErrorMessage } from '@/lib/api'
import { AgentStatusBadge, Avatar, EmptyState, ErrorState, formatRelative, PageHeader, TableSkeleton } from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectItem } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useForm } from 'react-hook-form'
import type { AgentProfile, AgentSkill, AgentStatus } from '@/lib/types'

interface AgentForm {
  user: string
  department?: string
  display_name?: string
  status: AgentStatus
  max_concurrent_inquiries: number
  accepts_auto_assignment: boolean
  is_active: boolean
  languages?: string
}

export function AgentManagementPage() {
  const profiles = useAgentProfiles()
  const users = useUsers()
  const departments = useDepartments()
  const mutations = useAgentProfileMutations()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<AgentProfile | null>(null)
  const [skillsFor, setSkillsFor] = useState<AgentProfile | null>(null)
  const [error, setError] = useState<string | null>(null)

  const { register, handleSubmit, reset, formState } = useForm<AgentForm>({
    defaultValues: {
      user: '',
      status: 'available',
      max_concurrent_inquiries: 5,
      accepts_auto_assignment: true,
      is_active: true,
    },
  })

  const openCreate = () => {
    setEditing(null)
    reset()
    setError(null)
    setDialogOpen(true)
  }

  const openEdit = (p: AgentProfile) => {
    setEditing(p)
    reset({
      user: p.user.id,
      department: p.department?.id ?? '',
      display_name: p.display_name,
      status: p.status,
      max_concurrent_inquiries: p.max_concurrent_inquiries,
      accepts_auto_assignment: p.accepts_auto_assignment,
      is_active: p.is_active,
      languages: (p.languages ?? []).join(', '),
    })
    setError(null)
    setDialogOpen(true)
  }

  const onSubmit = (data: AgentForm) => {
    if (!data.user) {
      setError('Please select a user for this agent profile.')
      return
    }
    const payload = {
      user: data.user,
      department: data.department || null,
      display_name: data.display_name ?? '',
      status: data.status,
      max_concurrent_inquiries: data.max_concurrent_inquiries,
      accepts_auto_assignment: data.accepts_auto_assignment,
      is_active: data.is_active,
      languages: (data.languages ?? '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    }
    const onErr = (e: unknown) => setError(apiErrorMessage(e))
    if (editing) {
      mutations.update.mutate(
        { id: editing.id, ...payload },
        { onSuccess: () => setDialogOpen(false), onError: onErr },
      )
    } else {
      mutations.create.mutate(payload, {
        onSuccess: () => setDialogOpen(false),
        onError: onErr,
      })
    }
  }

  return (
    <div>
      <PageHeader
        title="Agent Management"
        description="Routing profiles, capacity and skills for support agents."
        actions={<Button onClick={openCreate}>New agent profile</Button>}
      />

      {profiles.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={5} cols={6} /></CardContent></Card>
      ) : profiles.error ? (
        <ErrorState message={apiErrorMessage(profiles.error)} onRetry={() => profiles.refetch()} />
      ) : (profiles.data ?? []).length === 0 ? (
        <Card><EmptyState title="No agent profiles" description="Create a profile to make a member routable." /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Agent</TableHead>
                <TableHead>Department</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Workload</TableHead>
                <TableHead>Auto-assign</TableHead>
                <TableHead>Skills</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(profiles.data ?? []).map((p) => (
                <TableRow key={p.id}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <Avatar name={p.display_name || p.user.full_name} email={p.user.email} />
                      <div>
                        <p className="text-sm font-medium">{p.display_name || p.user.full_name || p.user.email}</p>
                        <p className="text-xs text-muted-foreground">{p.user.email}</p>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell className="text-sm">{p.department?.name ?? '—'}</TableCell>
                  <TableCell><AgentStatusBadge status={p.status} /></TableCell>
                  <TableCell className="text-sm">{p.current_workload} / {p.max_concurrent_inquiries}</TableCell>
                  <TableCell>{p.accepts_auto_assignment ? 'Yes' : 'No'}</TableCell>
                  <TableCell className="text-sm">{p.skills.length}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-2">
                      <Button variant="outline" size="sm" onClick={() => setSkillsFor(p)}>Skills</Button>
                      <Button variant="outline" size="sm" onClick={() => openEdit(p)}>Edit</Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      {/* Create / edit dialog */}
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editing ? 'Edit agent profile' : 'New agent profile'}</DialogTitle>
            <DialogDescription>Configure routing and capacity for this agent.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
            {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
            <div className="space-y-1.5">
              <Label>User *</Label>
              <Select {...register('user')} disabled={!!editing}>
                <SelectItem value="">Select a user…</SelectItem>
                {(users.data ?? [])
                  .filter((u) => u.is_active)
                  .map((u) => (
                    <SelectItem key={u.id} value={u.id}>{u.full_name || u.email} ({u.email})</SelectItem>
                  ))}
              </Select>
              {formState.errors.user && <p className="text-xs text-destructive">{formState.errors.user.message}</p>}
            </div>
            <div className="space-y-1.5">
              <Label>Department</Label>
              <Select {...register('department')}>
                <SelectItem value="">None</SelectItem>
                {(departments.data ?? []).map((d) => (
                  <SelectItem key={d.id} value={d.id}>{d.name}</SelectItem>
                ))}
              </Select>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label>Display name</Label>
                <Input {...register('display_name')} />
              </div>
              <div className="space-y-1.5">
                <Label>Status</Label>
                <Select {...register('status')}>
                  {['available', 'away', 'busy', 'offline'].map((s) => (
                    <SelectItem key={s} value={s}>{s}</SelectItem>
                  ))}
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label>Max concurrent inquiries</Label>
                <Input type="number" min={1} {...register('max_concurrent_inquiries')} />
                {formState.errors.max_concurrent_inquiries && (
                  <p className="text-xs text-destructive">{formState.errors.max_concurrent_inquiries.message}</p>
                )}
              </div>
              <div className="space-y-1.5">
                <Label>Languages (comma-separated)</Label>
                <Input placeholder="en, fr, de" {...register('languages')} />
              </div>
            </div>
            <div className="flex gap-6">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="h-4 w-4" {...register('accepts_auto_assignment')} />
                Accepts auto-assignment
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="h-4 w-4" {...register('is_active')} />
                Active
              </label>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={mutations.create.isPending || mutations.update.isPending}>
                {editing ? 'Save changes' : 'Create profile'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Skills dialog */}
      <SkillsDialog agent={skillsFor} onClose={() => setSkillsFor(null)} />
    </div>
  )
}

function SkillsDialog({ agent, onClose }: { agent: AgentProfile | null; onClose: () => void }) {
  const skills = useAgentSkills(agent?.id)
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [proficiency, setProficiency] = useState(3)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const addSkill = async () => {
    if (!agent || !code.trim()) return
    setBusy(true)
    setError(null)
    try {
      await api.post('/agent-skills/', {
        agent: agent.id,
        code: code.trim(),
        name: name.trim() || code.trim(),
        proficiency,
      })
      setCode('')
      setName('')
      skills.refetch()
    } catch (e) {
      setError(apiErrorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const removeSkill = async (s: AgentSkill) => {
    try {
      await api.delete(`/agent-skills/${s.id}/`)
      skills.refetch()
    } catch (e) {
      setError(apiErrorMessage(e))
    }
  }

  return (
    <Dialog open={!!agent} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Skills — {agent?.display_name || agent?.user.full_name}</DialogTitle>
          <DialogDescription>Skills used by the skill-based routing strategy.</DialogDescription>
        </DialogHeader>
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        <div className="space-y-2">
          {(skills.data ?? []).length === 0 && !skills.isLoading && (
            <p className="text-sm text-muted-foreground">No skills yet.</p>
          )}
          {(skills.data ?? []).map((s) => (
            <div key={s.id} className="flex items-center justify-between rounded border px-3 py-2 text-sm">
              <span>{s.name} <span className="text-xs text-muted-foreground">({s.code})</span></span>
              <div className="flex items-center gap-2">
                <Badge variant="secondary">{s.proficiency}/5</Badge>
                <Button variant="ghost" size="sm" onClick={() => removeSkill(s)}>Remove</Button>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-4 grid grid-cols-[1fr_1fr_80px_auto] items-end gap-2">
          <div><Label>Code</Label><Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="billing" /></div>
          <div><Label>Name</Label><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Billing" /></div>
          <div><Label>Level</Label><Input type="number" min={1} max={5} value={proficiency} onChange={(e) => setProficiency(Number(e.target.value))} /></div>
          <Button size="sm" onClick={addSkill} disabled={busy || !code.trim()}>Add</Button>
        </div>
        <p className="text-xs text-muted-foreground">{formatRelative(agent?.created_at)}</p>
      </DialogContent>
    </Dialog>
  )
}
