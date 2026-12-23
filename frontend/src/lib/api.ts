import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios'

const API_BASE = import.meta.env.VITE_API_URL ?? '/api/v1'

const ACCESS_KEY = 'ims.access'
const REFRESH_KEY = 'ims.refresh'

export const tokenStore = {
  get access() {
    return localStorage.getItem(ACCESS_KEY)
  },
  get refresh() {
    return localStorage.getItem(REFRESH_KEY)
  },
  set(access: string, refresh: string) {
    localStorage.setItem(ACCESS_KEY, access)
    localStorage.setItem(REFRESH_KEY, refresh)
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY)
    localStorage.removeItem(REFRESH_KEY)
  },
}

export const api = axios.create({
  baseURL: API_BASE,
  headers: { 'Content-Type': 'application/json' },
})

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = tokenStore.access
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let refreshing: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refresh = tokenStore.refresh
  if (!refresh) return null
  try {
    const { data } = await axios.post(`${API_BASE}/auth/token/refresh/`, {
      refresh,
    })
    tokenStore.set(data.access, data.refresh ?? refresh)
    return data.access as string
  } catch {
    tokenStore.clear()
    return null
  }
}

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const original = error.config as InternalAxiosRequestConfig & {
      _retried?: boolean
    }
    const isAuthRoute = original?.url?.includes('/auth/')
    if (
      error.response?.status === 401 &&
      original &&
      !original._retried &&
      !isAuthRoute
    ) {
      original._retried = true
      refreshing = refreshing ?? refreshAccessToken()
      const access = await refreshing
      refreshing = null
      if (access) {
        original.headers.Authorization = `Bearer ${access}`
        return api(original)
      }
      // Force re-login by notifying the app.
      window.dispatchEvent(new Event('ims:unauthorized'))
    }
    return Promise.reject(error)
  },
)

/** Extract a human-readable message from a DRF error response. */
export function apiErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as Record<string, unknown> | undefined
    if (data) {
      if (typeof data.detail === 'string') return data.detail
      const first = Object.values(data)[0]
      if (Array.isArray(first) && first.length) return String(first[0])
      if (typeof first === 'string') return first
      if (first && typeof first === 'object') {
        const inner = Object.values(first as Record<string, unknown>)[0]
        if (Array.isArray(inner) && inner.length) return String(inner[0])
      }
      return 'Request failed.'
    }
    if (error.message === 'Network Error') {
      return 'Cannot reach the server. Is the API running?'
    }
  }
  return 'Something went wrong.'
}
