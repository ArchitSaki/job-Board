'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bookmark, Play, Trash2 } from 'lucide-react'
import Link from 'next/link'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import { JobCard, JobCardSkeleton } from '@/components/jobs/job-card'
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  ErrorState,
} from '@/components/ui'
import { api } from '@/lib/api'
import { relativeTime } from '@/lib/utils'

export default function SavedJobsPage() {
  const queryClient = useQueryClient()
  const [page, setPage] = React.useState(1)

  const saved = useQuery({
    queryKey: ['saved-jobs', page],
    queryFn: () => api.jobs.saved({ page, page_size: 20 }),
  })

  const searches = useQuery({
    queryKey: ['saved-searches'],
    queryFn: api.jobs.savedSearches.list,
  })

  const runSearch = useMutation({
    mutationFn: (id: string) => {
      const search = searches.data?.find((item) => item.id === id)
      return api.jobs.discover({
        queries: search?.filters.roles ?? undefined,
        locations: search?.filters.locations ?? undefined,
      })
    },
    onSuccess: (result) => toast.success(result.message),
    onError: (error: Error) => toast.error(error.message),
  })

  const removeSearch = useMutation({
    mutationFn: api.jobs.savedSearches.remove,
    onSuccess: () => {
      toast.success('Saved search removed')
      void queryClient.invalidateQueries({ queryKey: ['saved-searches'] })
    },
  })

  const totalPages = saved.data ? Math.max(1, Math.ceil(saved.data.total / 20)) : 1

  return (
    <>
      <PageHeader
        title="Saved jobs"
        description="Jobs you bookmarked, plus your saved searches."
      />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {saved.isError && (
            <ErrorState
              message={(saved.error as Error).message}
              onRetry={() => void saved.refetch()}
            />
          )}

          {saved.isLoading &&
            Array.from({ length: 3 }).map((_, index) => <JobCardSkeleton key={index} />)}

          {saved.data?.items.length === 0 && (
            <EmptyState
              icon={Bookmark}
              title="No saved jobs yet"
              description="Bookmark jobs from the Discover page to keep them here."
              action={
                <Link href="/jobs">
                  <Button>Browse jobs</Button>
                </Link>
              }
            />
          )}

          {saved.data?.items.map((job) => <JobCard key={job.id} job={job} />)}

          {saved.data && saved.data.total > 20 && (
            <div className="flex items-center justify-center gap-2 pt-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((value) => value - 1)}
              >
                Previous
              </Button>
              <span className="px-2 text-sm text-muted-foreground">
                Page {page} of {totalPages}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage((value) => value + 1)}
              >
                Next
              </Button>
            </div>
          )}
        </div>

        <Card className="h-fit">
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Saved searches</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {!searches.data?.length && (
              <p className="text-sm text-muted-foreground">
                Save a search from the Discover page to re-run it in one click.
              </p>
            )}

            {searches.data?.map((search) => (
              <div key={search.id} className="rounded-md border p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{search.name}</p>
                    {search.query_text && (
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        “{search.query_text}”
                      </p>
                    )}
                  </div>
                  {search.is_alert && <Badge variant="success">Alert</Badge>}
                </div>

                <div className="mt-2 flex flex-wrap gap-1">
                  {search.filters.roles?.slice(0, 3).map((role) => (
                    <Badge key={role} variant="muted">
                      {role}
                    </Badge>
                  ))}
                  {search.filters.locations?.slice(0, 2).map((location) => (
                    <Badge key={location} variant="muted">
                      {location}
                    </Badge>
                  ))}
                </div>

                <div className="mt-2 flex items-center gap-1">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => runSearch.mutate(search.id)}
                    loading={runSearch.isPending && runSearch.variables === search.id}
                  >
                    <Play className="h-3 w-3" /> Run
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => removeSearch.mutate(search.id)}
                    aria-label="Delete saved search"
                  >
                    <Trash2 className="h-3 w-3" />
                  </Button>
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    {search.last_run_at ? relativeTime(search.last_run_at) : 'never run'}
                  </span>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </>
  )
}
