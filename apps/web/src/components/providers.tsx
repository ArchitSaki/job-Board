'use client'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from 'next-themes'
import { useRouter } from 'next/navigation'
import * as React from 'react'
import { Toaster } from 'sonner'

import { ApiError, api, tokenStore } from '@/lib/api'
import type { SystemConfig, User } from '@/lib/types'

// --------------------------------------------------------------- auth
interface AuthState {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, fullName: string) => Promise<void>
  logout: () => void
  refresh: () => Promise<void>
}

const AuthContext = React.createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const context = React.useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside <Providers>')
  return context
}

function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = React.useState<User | null>(null)
  const [loading, setLoading] = React.useState(true)
  const router = useRouter()

  const loadUser = React.useCallback(async () => {
    if (!tokenStore.access) {
      setUser(null)
      setLoading(false)
      return
    }
    try {
      setUser(await api.auth.me())
    } catch (error) {
      if (error instanceof ApiError && error.isAuthError) tokenStore.clear()
      setUser(null)
    } finally {
      setLoading(false)
    }
  }, [])

  React.useEffect(() => {
    void loadUser()
  }, [loadUser])

  const login = React.useCallback(
    async (email: string, password: string) => {
      const response = await api.auth.login({ email, password })
      tokenStore.set(response.tokens)
      setUser(response.user)
      router.push('/dashboard')
    },
    [router],
  )

  const register = React.useCallback(
    async (email: string, password: string, fullName: string) => {
      const response = await api.auth.register({ email, password, full_name: fullName })
      tokenStore.set(response.tokens)
      setUser(response.user)
      router.push('/profile')
    },
    [router],
  )

  const logout = React.useCallback(() => {
    tokenStore.clear()
    setUser(null)
    router.push('/login')
  }, [router])

  const value = React.useMemo(
    () => ({ user, loading, login, register, logout, refresh: loadUser }),
    [user, loading, login, register, logout, loadUser],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// ------------------------------------------------------------- app config
const ConfigContext = React.createContext<SystemConfig | null>(null)

/** Server capability flags (LLM configured, queue mode, limits). */
export function useSystemConfig(): SystemConfig | null {
  return React.useContext(ConfigContext)
}

function ConfigProvider({ children }: { children: React.ReactNode }) {
  const [config, setConfig] = React.useState<SystemConfig | null>(null)

  React.useEffect(() => {
    let cancelled = false
    const load = async () => {
      if (!tokenStore.access) return
      try {
        const result = await api.system.config()
        if (!cancelled) setConfig(result)
      } catch {
        /* config is advisory; the app works without it */
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [])

  return <ConfigContext.Provider value={config}>{children}</ConfigContext.Provider>
}

// ------------------------------------------------------------------ root
export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = React.useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            refetchOnWindowFocus: false,
            retry: (failureCount, error) => {
              // Never retry auth or validation failures.
              if (error instanceof ApiError && error.status > 0 && error.status < 500) return false
              return failureCount < 2
            },
          },
        },
      }),
  )

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
        <AuthProvider>
          <ConfigProvider>{children}</ConfigProvider>
        </AuthProvider>
        <Toaster richColors closeButton position="bottom-right" />
      </ThemeProvider>
    </QueryClientProvider>
  )
}
