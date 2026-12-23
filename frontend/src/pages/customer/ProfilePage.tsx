import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { api } from '@/lib/api'
import { useAuth, apiErrorMessage } from '@/lib/auth'
import { roleCodes, roleLabel } from '@/lib/roles'
import type { User } from '@/lib/types'
import { Avatar, PageHeader } from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

const profileSchema = z.object({
  full_name: z.string().max(255),
})
const passwordSchema = z
  .object({
    old_password: z.string().min(1, 'Current password is required'),
    new_password: z.string().min(8, 'At least 8 characters'),
    new_password_confirm: z.string(),
  })
  .refine((d) => d.new_password === d.new_password_confirm, {
    path: ['new_password_confirm'],
    message: 'Passwords do not match',
  })

export function ProfilePage() {
  const { user, refreshUser } = useAuth()
  const [profileMsg, setProfileMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [pwMsg, setPwMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const profileForm = useForm<{ full_name: string }>({
    resolver: zodResolver(profileSchema),
    values: { full_name: user?.full_name ?? '' },
  })
  const pwForm = useForm<z.infer<typeof passwordSchema>>({
    resolver: zodResolver(passwordSchema),
  })

  const saveProfile = profileForm.handleSubmit(async (data) => {
    setProfileMsg(null)
    try {
      await api.patch<User>('/auth/me/', { full_name: data.full_name })
      await refreshUser()
      setProfileMsg({ ok: true, text: 'Profile updated.' })
    } catch (e) {
      setProfileMsg({ ok: false, text: apiErrorMessage(e) })
    }
  })

  const changePassword = pwForm.handleSubmit(async (data) => {
    setPwMsg(null)
    try {
      await api.post('/auth/me/password/', {
        old_password: data.old_password,
        new_password: data.new_password,
        new_password_confirm: data.new_password_confirm,
      })
      pwForm.reset()
      setPwMsg({ ok: true, text: 'Password changed.' })
    } catch (e) {
      setPwMsg({ ok: false, text: apiErrorMessage(e) })
    }
  })

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageHeader title="Profile" description="Your account details and security settings." />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-3 text-base">
            <Avatar name={user?.full_name} email={user?.email} className="h-10 w-10" />
            <div>
              <p>{user?.full_name || user?.email}</p>
              <p className="text-xs font-normal text-muted-foreground">{user?.email}</p>
            </div>
          </CardTitle>
          <CardDescription>
            Roles:{' '}
            {roleCodes(user).map((r) => (
              <Badge key={r} variant="secondary" className="ml-1">
                {roleLabel(r)}
              </Badge>
            ))}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={saveProfile} className="space-y-4">
            {profileMsg && (
              <Alert variant={profileMsg.ok ? 'success' : 'destructive'}>
                <AlertDescription>{profileMsg.text}</AlertDescription>
              </Alert>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="full_name">Full name</Label>
              <Input id="full_name" {...profileForm.register('full_name')} />
            </div>
            <div className="space-y-1.5">
              <Label>Email</Label>
              <Input value={user?.email ?? ''} disabled />
              <p className="text-xs text-muted-foreground">Email cannot be changed.</p>
            </div>
            <Button type="submit" disabled={profileForm.formState.isSubmitting}>
              Save changes
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Change password</CardTitle>
          <CardDescription>Use a strong, unique password.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={changePassword} className="space-y-4">
            {pwMsg && (
              <Alert variant={pwMsg.ok ? 'success' : 'destructive'}>
                <AlertDescription>{pwMsg.text}</AlertDescription>
              </Alert>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="old_password">Current password</Label>
              <Input id="old_password" type="password" {...pwForm.register('old_password')} />
              {pwForm.formState.errors.old_password && (
                <p className="text-xs text-destructive">{pwForm.formState.errors.old_password.message}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new_password">New password</Label>
              <Input id="new_password" type="password" {...pwForm.register('new_password')} />
              {pwForm.formState.errors.new_password && (
                <p className="text-xs text-destructive">{pwForm.formState.errors.new_password.message}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new_password_confirm">Confirm new password</Label>
              <Input id="new_password_confirm" type="password" {...pwForm.register('new_password_confirm')} />
              {pwForm.formState.errors.new_password_confirm && (
                <p className="text-xs text-destructive">{pwForm.formState.errors.new_password_confirm.message}</p>
              )}
            </div>
            <Button type="submit" disabled={pwForm.formState.isSubmitting}>
              Change password
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
