import { useState } from 'react'
import { useCreateDepartment, useDepartments, useUpdateDepartment } from '@/lib/hooks'
import { apiErrorMessage } from '@/lib/api'
import { EmptyState, ErrorState, formatDate, PageHeader, TableSkeleton } from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { Department } from '@/lib/types'

export function DepartmentManagementPage() {
  const departments = useDepartments()
  const create = useCreateDepartment()
  const update = useUpdateDepartment()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<Department | null>(null)
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)

  const openCreate = () => {
    setEditing(null)
    setName('')
    setCode('')
    setError(null)
    setDialogOpen(true)
  }

  const openEdit = (d: Department) => {
    setEditing(d)
    setName(d.name)
    setCode(d.code)
    setError(null)
    setDialogOpen(true)
  }

  const submit = () => {
    setError(null)
    const onErr = (e: unknown) => setError(apiErrorMessage(e))
    if (editing) {
      update.mutate({ id: editing.id, name, code }, { onSuccess: () => setDialogOpen(false), onError: onErr })
    } else {
      create.mutate({ name, code }, { onSuccess: () => setDialogOpen(false), onError: onErr })
    }
  }

  const toggleActive = (d: Department) => {
    update.mutate({ id: d.id, is_active: !d.is_active }, { onError: onErrGlobal })
  }
  const [globalError, setGlobalError] = useState<string | null>(null)
  const onErrGlobal = (e: unknown) => setGlobalError(apiErrorMessage(e))

  return (
    <div>
      <PageHeader
        title="Department Management"
        description="Organizational units used for routing and reporting."
        actions={<Button onClick={openCreate}>New department</Button>}
      />
      {globalError && (
        <Alert variant="destructive" className="mb-4"><AlertDescription>{globalError}</AlertDescription></Alert>
      )}

      {departments.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={5} cols={4} /></CardContent></Card>
      ) : departments.error ? (
        <ErrorState message={apiErrorMessage(departments.error)} onRetry={() => departments.refetch()} />
      ) : (departments.data ?? []).length === 0 ? (
        <Card><EmptyState title="No departments" description="Create departments to organize routing and teams." /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Code</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Created</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(departments.data ?? []).map((d) => (
                <TableRow key={d.id}>
                  <TableCell className="font-medium">{d.name}</TableCell>
                  <TableCell className="font-mono text-xs">{d.code}</TableCell>
                  <TableCell>
                    <Badge variant={d.is_active ? 'success' : 'secondary'}>
                      {d.is_active ? 'Active' : 'Inactive'}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(d.created_at)}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-2">
                      <Button variant="outline" size="sm" onClick={() => openEdit(d)}>Edit</Button>
                      <Button variant="outline" size="sm" onClick={() => toggleActive(d)}>
                        {d.is_active ? 'Deactivate' : 'Activate'}
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editing ? 'Edit department' : 'New department'}</DialogTitle>
            <DialogDescription>Departments group agents and inquiries for routing.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
            <div className="space-y-1.5">
              <Label>Name *</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Billing Support" />
            </div>
            <div className="space-y-1.5">
              <Label>Code *</Label>
              <Input value={code} onChange={(e) => setCode(e.target.value.toLowerCase().replace(/\s+/g, '-'))} placeholder="billing-support" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button>
            <Button onClick={submit} disabled={create.isPending || update.isPending || !name || !code}>
              {editing ? 'Save' : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
