import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { api, apiErrorMessage, tokenStore } from './api'
import type { LoginResponse, User } from './types'

interface AuthContextValue {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<User>
  register: (
    email: string,
    password: string,
    passwordConfirm: string,
    fullName: string,
  ) => Promise<void>
  logout: () => Promise<void>
  refreshUser: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  const refreshUser = useCallback(async () => {
    try {
      const { data } = await api.get<User>('/auth/me/')
      setUser(data)
    } catch {
      setUser(null)
      tokenStore.clear()
    }
  }, [])

  useEffect(() => {
    if (!tokenStore.access) {
      setLoading(false)
      return
    }
    refreshUser().finally(() => setLoading(false))
  }, [refreshUser])

  useEffect(() => {
    const onUnauthorized = () => {
      setUser(null)
      tokenStore.clear()
    }
    window.addEventListener('ims:unauthorized', onUnauthorized)
    return () => window.removeEventListener('ims:unauthorized', onUnauthorized)
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const { data } = await api.post<LoginResponse>('/auth/token/', {
      email,
      password,
    })
    tokenStore.set(data.access, data.refresh)
    setUser(data.user)
    return data.user
  }, [])

  const register = useCallback(
    async (
      email: string,
      password: string,
      passwordConfirm: string,
      fullName: string,
    ) => {
      await api.post('/auth/register/', {
        email,
        password,
        password_confirm: passwordConfirm,
        full_name: fullName,
      })
    },
    [],
  )

  const logout = useCallback(async () => {
    const refresh = tokenStore.refresh
    try {
      if (refresh) await api.post('/auth/logout/', { refresh })
    } catch {
      // Ignore — tokens are cleared locally regardless.
    } finally {
      tokenStore.clear()
      setUser(null)
    }
  }, [])

  const value = useMemo(
    () => ({ user, loading, login, register, logout, refreshUser }),
    [user, loading, login, register, logout, refreshUser],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}

export { apiErrorMessage }
