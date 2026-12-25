'use client'

import { useQuery } from '@tanstack/react-query'
import {
  BarChart3,
  Bell,
  Bookmark,
  Briefcase,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  MessagesSquare,
  Moon,
  Search,
  Settings,
  Sun,
  User as UserIcon,
  X,
} from 'lucide-react'
import { useTheme } from 'next-themes'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import * as React from 'react'

import { useAuth, useSystemConfig } from '@/components/providers'
import { Badge, Button, Skeleton } from '@/components/ui'
import { api } from '@/lib/api'
import { cn, initials, relativeTime } from '@/lib/utils'

const NAVIGATION = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/jobs', label: 'Discover Jobs', icon: Search },
  { href: '/saved', label: 'Saved Jobs', icon: Bookmark },
  { href: '/applications', label: 'Applications', icon: Briefcase },
  { href: '/interviews', label: 'Interviews', icon: MessagesSquare },
  { href: '/resumes', label: 'Resumes', icon: FileText },
  { href: '/analytics', label: 'Analytics', icon: BarChart3 },
  { href: '/profile', label: 'Profile', icon: UserIcon },
  { href: '/settings', label: 'Settings', icon: Settings },
] as const

function ThemeToggle() {
  const { theme, setTheme } = useTheme()
  const [mounted, setMounted] = React.useState(false)
  React.useEffect(() => setMounted(true), [])

  if (!mounted) return <div className="h-9 w-9" />

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label="Toggle theme"
      onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
    >
      <Sun className="h-4 w-4 dark:hidden" />
      <Moon className="hidden h-4 w-4 dark:block" />
    </Button>
  )
}

function NotificationsBell() {
  const [open, setOpen] = React.useState(false)
  const { data, refetch } = useQuery({
    queryKey: ['notifications'],
    queryFn: () => api.notifications.list({ limit: 12 }),
    refetchInterval: 60_000,
  })

  const unread = data?.filter((item) => !item.is_read).length ?? 0

  return (
    <div className="relative">
      <Button
        variant="ghost"
        size="icon"
        aria-label="Notifications"
        onClick={() => setOpen((value) => !value)}
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute right-1.5 top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">
            {unread > 9 ? '9+' : unread}
          </span>
        )}
      </Button>

      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute right-0 z-50 mt-2 w-80 rounded-lg border bg-popover p-2 shadow-lg">
            <div className="flex items-center justify-between px-2 py-1">
              <p className="text-sm font-medium">Notifications</p>
              {unread > 0 && (
                <button
                  className="text-xs text-primary hover:underline"
                  onClick={async () => {
                    await api.notifications.markAllRead()
                    void refetch()
                  }}
                >
                  Mark all read
                </button>
              )}
            </div>
            <div className="max-h-80 overflow-y-auto">
              {!data?.length && (
                <p className="px-2 py-6 text-center text-sm text-muted-foreground">
                  Nothing yet.
                </p>
              )}
              {data?.map((item) => (
                <Link
                  key={item.id}
                  href={item.link || '/dashboard'}
                  onClick={async () => {
                    setOpen(false)
                    if (!item.is_read) {
                      await api.notifications.markRead(item.id)
                      void refetch()
                    }
                  }}
                  className={cn(
                    'block rounded-md px-2 py-2 text-sm hover:bg-accent',
                    !item.is_read && 'bg-accent/40',
                  )}
                >
                  <p className="font-medium leading-snug">{item.title}</p>
                  {item.body && (
                    <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{item.body}</p>
                  )}
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    {relativeTime(item.created_at)}
                  </p>
                </Link>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  )
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname()

  return (
    <nav className="flex h-full flex-col gap-1 p-3">
      <Link
        href="/dashboard"
        onClick={onNavigate}
        className="mb-4 flex items-center gap-2 px-2 py-1"
      >
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
          JP
        </div>
        <span className="text-base font-semibold tracking-tight">JobPilot</span>
      </Link>

      {NAVIGATION.map(({ href, label, icon: Icon }) => {
        const active = pathname === href || pathname.startsWith(`${href}/`)
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            className={cn(
              'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
              active
                ? 'bg-accent text-accent-foreground'
                : 'text-muted-foreground hover:bg-accent/60 hover:text-foreground',
            )}
          >
            <Icon className="h-4 w-4 shrink-0" />
            {label}
          </Link>
        )
      })}
    </nav>
  )
}

/** Tells the user plainly when AI features are running in deterministic mode. */
function CapabilityBanner() {
  const config = useSystemConfig()
  if (!config || config.llm.configured) return null

  return (
    <div className="border-b bg-muted/60 px-4 py-2 text-center text-xs text-muted-foreground">
      No AI provider configured — analysis, matching and tailoring are running in{' '}
      <span className="font-medium text-foreground">deterministic mode</span>. Everything works;
      add an API key in Settings for LLM-assisted wording.
    </div>
  )
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth()
  const router = useRouter()
  const pathname = usePathname()
  const [mobileOpen, setMobileOpen] = React.useState(false)

  React.useEffect(() => {
    if (!loading && !user) router.replace('/login')
  }, [loading, user, router])

  React.useEffect(() => {
    setMobileOpen(false)
  }, [pathname])

  if (loading) {
    return (
      <div className="flex min-h-screen">
        <div className="hidden w-60 border-r p-4 lg:block">
          <Skeleton className="mb-6 h-8 w-32" />
          {Array.from({ length: 8 }).map((_, index) => (
            <Skeleton key={index} className="mb-2 h-9 w-full" />
          ))}
        </div>
        <div className="flex-1 p-8">
          <Skeleton className="mb-4 h-9 w-64" />
          <Skeleton className="h-64 w-full" />
        </div>
      </div>
    )
  }

  if (!user) return null

  return (
    <div className="flex min-h-screen bg-background">
      <aside className="hidden w-60 shrink-0 border-r lg:block">
        <div className="sticky top-0 h-screen overflow-y-auto">
          <Sidebar />
        </div>
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
          <aside className="absolute left-0 top-0 h-full w-64 border-r bg-background">
            <div className="flex justify-end p-2">
              <Button variant="ghost" size="icon" onClick={() => setMobileOpen(false)}>
                <X className="h-4 w-4" />
              </Button>
            </div>
            <Sidebar onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <CapabilityBanner />

        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </Button>

          <div className="flex-1" />

          <NotificationsBell />
          <ThemeToggle />

          <div className="flex items-center gap-2 border-l pl-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-secondary text-xs font-semibold">
              {initials(user.full_name || user.email)}
            </div>
            <div className="hidden text-left sm:block">
              <p className="text-xs font-medium leading-tight">
                {user.full_name || 'Candidate'}
              </p>
              <p className="text-[11px] leading-tight text-muted-foreground">{user.email}</p>
            </div>
            <Button variant="ghost" size="icon" onClick={logout} aria-label="Sign out">
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </div>
    </div>
  )
}

export function PageHeader({
  title,
  description,
  actions,
  badge,
}: {
  title: string
  description?: string
  actions?: React.ReactNode
  badge?: string
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="truncate text-2xl font-semibold tracking-tight">{title}</h1>
          {badge && <Badge variant="secondary">{badge}</Badge>}
        </div>
        {description && (
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{description}</p>
        )}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}
