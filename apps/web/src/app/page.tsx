'use client'

import { useRouter } from 'next/navigation'
import * as React from 'react'

import { useAuth } from '@/components/providers'
import { Spinner } from '@/components/ui'

/** Entry point: send the visitor to the dashboard or the login screen. */
export default function IndexPage() {
  const { user, loading } = useAuth()
  const router = useRouter()

  React.useEffect(() => {
    if (loading) return
    router.replace(user ? '/dashboard' : '/login')
  }, [user, loading, router])

  return (
    <div className="flex min-h-screen items-center justify-center">
      <Spinner className="h-6 w-6 text-muted-foreground" />
    </div>
  )
}
