import type { User } from './types'

export type AppRole =
  | 'customer'
  | 'support_agent'
  | 'team_leader'
  | 'manager'
  | 'system_admin'

export const STAFF_ROLES: AppRole[] = [
  'support_agent',
  'team_leader',
  'manager',
  'system_admin',
]

export const ADMIN_ROLES: AppRole[] = ['manager', 'system_admin']

export function roleCodes(user: User | null): string[] {
  if (!user) return []
  return user.roles.map((r) => (typeof r === 'string' ? r : r.code))
}

export function hasAnyRole(user: User | null, roles: string[]): boolean {
  const codes = roleCodes(user)
  return roles.some((r) => codes.includes(r))
}

export function isStaff(user: User | null): boolean {
  return hasAnyRole(user, STAFF_ROLES)
}

export function isAdmin(user: User | null): boolean {
  return hasAnyRole(user, ADMIN_ROLES)
}

export function isManagerOrAdmin(user: User | null): boolean {
  return hasAnyRole(user, ADMIN_ROLES)
}

export function homePathFor(user: User | null): string {
  if (isAdmin(user)) return '/admin/overview'
  if (isStaff(user)) return '/workspace/dashboard'
  return '/portal/dashboard'
}

export function roleLabel(code: string): string {
  return code
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ')
}
