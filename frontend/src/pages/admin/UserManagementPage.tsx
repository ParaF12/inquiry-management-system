import { useState } from 'react'
import { useUsers, useUserMutations, useRoles } from '@/lib/hooks'
import { apiErrorMessage } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { roleCodes, roleLabel } from '@/lib/roles'
import { Avatar, EmptyState, ErrorState, formatDate, PageHeader, TableSkeleton } from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { User } from '@/lib/types'

export function UserManagementPage() {
  const users = useUsers()
  const roles = useRoles()
  const mutations = useUserMutations()
  const { user: me } = useAuth()
  const [editing, setEditing] = useState<User | null>(null)
  const [selectedRoles, setSelectedRoles] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)

  const openRoles = (u: User) => {
    setEditing(u)
    setSelectedRoles(roleCodes(u))
    setError(null)
  }

  const saveRoles = () => {
    if (!editing) return
    mutations.setRoles.mutate(
      { id: editing.id, codes: selectedRoles },
      {
        onSuccess: () => setEditing(null),
        onError: (e) => setError(apiErrorMessage(e)),
      },
    )
  }

  const toggleActive = (u: User) => {
    mutations.activate.mutate(
      { id: u.id, active: !u.is_active },
      { onError: (e) => setError(apiErrorMessage(e)) },
    )
  }

  const allRoles = roles.data ?? []

  return (
    <div>
      <PageHeader title="User Management" description="Tenant members, roles and account status." />
      {error && !editing && (
        <Alert variant="destructive" className="mb-4"><AlertDescription>{error}</AlertDescription></Alert>
      )}

      {users.isLoading ? (
        <Card><CardContent className="p-0"><TableSkeleton rows={6} cols={6} /></CardContent></Card>
      ) : users.error ? (
        <ErrorState message={apiErrorMessage(users.error)} onRetry={() => users.refetch()} />
      ) : (users.data ?? []).length === 0 ? (
        <Card><EmptyState title="No users found" /></Card>
      ) : (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>User</TableHead>
                <TableHead>Roles</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Joined</TableHead>
                <TableHead>Last login</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(users.data ?? []).map((u) => (
                <TableRow key={u.id}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <Avatar name={u.full_name} email={u.email} />
                      <div>
                        <p className="text-sm font-medium">{u.full_name || u.email}</p>
                        <p className="text-xs text-muted-foreground">{u.email}</p>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {roleCodes(u).map((r) => (
                        <Badge key={r} variant="secondary" className="text-[10px]">{roleLabel(r)}</Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge variant={u.is_active ? 'success' : 'secondary'}>
                      {u.is_active ? 'Active' : 'Disabled'}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(u.date_joined)}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(u.last_login)}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-2">
                      <Button variant="outline" size="sm" onClick={() => openRoles(u)}>
                        Roles
                      </Button>
                      {u.id !== me?.id && (
                        <Button
                          variant={u.is_active ? 'destructive' : 'secondary'}
                          size="sm"
                          disabled={mutations.activate.isPending}
                          onClick={() => toggleActive(u)}
                        >
                          {u.is_active ? 'Deactivate' : 'Activate'}
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Manage roles — {editing?.email}</DialogTitle>
            <DialogDescription>Select the roles this user should have.</DialogDescription>
          </DialogHeader>
          {error && (
            <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>
          )}
          <div className="space-y-2">
            {allRoles.length === 0 ? (
              <p className="text-sm text-muted-foreground">Loading roles…</p>
            ) : (
              allRoles.map((r) => (
                <label key={r.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={selectedRoles.includes(r.code)}
                    onChange={(e) =>
                      setSelectedRoles((prev) =>
                        e.target.checked ? [...prev, r.code] : prev.filter((c) => c !== r.code),
                      )
                    }
                    className="h-4 w-4"
                  />
                  {r.name} <span className="text-xs text-muted-foreground">({r.code})</span>
                </label>
              ))
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditing(null)}>Cancel</Button>
            <Button onClick={saveRoles} disabled={mutations.setRoles.isPending}>
              {mutations.setRoles.isPending ? 'Saving…' : 'Save roles'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
