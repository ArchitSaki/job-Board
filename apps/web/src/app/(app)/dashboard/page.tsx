'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CalendarClock,
  ExternalLink,
  FileText,
  MapPin,
  RefreshCw,
  Search,
  Sparkles,
  Wallet,
} from 'lucide-react'
import Link from 'next/link'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  ErrorState,
  Progress,
  ScoreDonut,
  Skeleton,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { TopJob } from '@/lib/types'
import {
  RECOMMENDATION_STYLES,
  REMOTE_LABELS,
  cn,
  formatSalary,
  humanize,
  relativeTime,
} from '@/lib/utils'

function StatCard({
  label,
  value,
  unit,
  hint,
}: {
  label: string
  value: number
  unit: string
  hint?: string
}) {
  return (
    <Card className="p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">
        {unit === 'percent' ? `${value.toFixed(0)}%` : value.toLocaleString('en-IN')}
      </p>
      {hint && <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>}
    </Card>
  )
}

function TopJobCard({ job }: { job: TopJob }) {
  const recommendation = RECOMMENDATION_STYLES[job.recommendation]

  return (
    <Card className="p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={`/jobs/${job.id}`}
              className="truncate font-semibold hover:text-primary hover:underline"
            >
              {job.title}
            </Link>
            <Badge className={cn('border', recommendation.className)}>{recommendation.label}</Badge>
            {job.source_count > 1 && (
              <Badge variant="outline">Found on {job.source_count} sources</Badge>
            )}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Building2 className="h-3.5 w-3.5" />
              {job.company}
            </span>
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3.5 w-3.5" />
              {job.location || REMOTE_LABELS[job.remote_type]}
            </span>
            <span className="inline-flex items-center gap-1">
              <Wallet className="h-3.5 w-3.5" />
              {formatSalary(job.salary_min, job.salary_max, job.salary_currency || 'INR')}
            </span>
          </div>

          {job.strengths.length > 0 && (
            <p className="mt-2 text-sm text-muted-foreground">
              <span className="font-medium text-success">Why: </span>
              {job.strengths.slice(0, 3).join(' · ')}
            </p>
          )}
          {job.missing_requirements.length > 0 && (
            <p className="mt-1 text-sm text-muted-foreground">
              <span className="font-medium text-warning">Missing: </span>
              {job.missing_requirements.slice(0, 3).join(', ')}
            </p>
          )}

          <div className="mt-3 flex flex-wrap gap-2">
            <Link href={`/jobs/${job.id}?tailor=1`}>
              <Button size="sm" variant="outline">
                <FileText className="h-3.5 w-3.5" /> Tailor resume
              </Button>
            </Link>
            {job.application_url && (
              <a href={job.application_url} target="_blank" rel="noopener noreferrer">
                <Button size="sm">
                  Apply <ExternalLink className="h-3.5 w-3.5" />
                </Button>
              </a>
            )}
            <span className="ml-auto self-center text-xs text-muted-foreground">
              {relativeTime(job.posting_date)}
            </span>
          </div>
        </div>

        <ScoreDonut score={job.match_score} label="match" />
      </div>
    </Card>
  )
}

export default function DashboardPage() {
  const queryClient = useQueryClient()

  const dashboard = useQuery({
    queryKey: ['dashboard'],
    queryFn: api.analytics.dashboard,
  })

  const today = useQuery({
    queryKey: ['today-actions'],
    queryFn: api.applications.today,
  })

  const discover = useMutation({
    mutationFn: () => api.jobs.discover({ score_matches: true }),
    onSuccess: (result) => {
      toast.success(result.message, {
        description: result.executed_inline
          ? 'Running in this process — refresh in a moment.'
          : 'Queued to a background worker.',
      })
      setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
        void queryClient.invalidateQueries({ queryKey: ['jobs'] })
      }, 4000)
    },
    onError: (error: Error) => toast.error(error.message),
  })

  if (dashboard.isError) {
    return (
      <ErrorState
        message={(dashboard.error as Error).message}
        onRetry={() => void dashboard.refetch()}
      />
    )
  }

  const data = dashboard.data

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Your job search at a glance."
        actions={
          <>
            <Link href="/jobs">
              <Button variant="outline">
                <Search className="h-4 w-4" /> Browse jobs
              </Button>
            </Link>
            <Button onClick={() => discover.mutate()} loading={discover.isPending}>
              <RefreshCw className="h-4 w-4" /> Find new jobs
            </Button>
          </>
        }
      />

      {data && data.profile_completeness < 80 && (
        <Card className="mb-6 border-warning/40 bg-warning/5">
          <CardContent className="flex flex-col gap-3 pt-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex-1">
              <p className="flex items-center gap-2 font-medium">
                <AlertCircle className="h-4 w-4 text-warning" />
                Your profile is {data.profile_completeness}% complete
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                Match scores and tailored resumes are only as good as your profile — it is the
                single source of truth for every resume claim.
              </p>
              <Progress value={data.profile_completeness} className="mt-3 max-w-sm" />
            </div>
            <Link href="/profile">
              <Button variant="outline">
                Complete profile <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
          </CardContent>
        </Card>
      )}

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
        {dashboard.isLoading
          ? Array.from({ length: 8 }).map((_, index) => (
              <Skeleton key={index} className="h-[86px]" />
            ))
          : data?.cards.map((card) => (
              <StatCard
                key={card.key}
                label={card.label}
                value={card.value}
                unit={card.unit}
                hint={card.hint}
              />
            ))}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Sparkles className="h-4 w-4 text-primary" />
              Top jobs for you today
            </h2>
            <Link href="/jobs" className="text-sm text-primary hover:underline">
              See all
            </Link>
          </div>

          <div className="space-y-3">
            {dashboard.isLoading &&
              Array.from({ length: 3 }).map((_, index) => (
                <Skeleton key={index} className="h-40" />
              ))}

            {!dashboard.isLoading && !data?.top_jobs_today.length && (
              <EmptyState
                icon={Search}
                title="No matched jobs yet"
                description="Run a discovery pass to pull in live postings from your enabled sources, then JobPilot will score them against your profile."
                action={
                  <Button onClick={() => discover.mutate()} loading={discover.isPending}>
                    <RefreshCw className="h-4 w-4" /> Find jobs now
                  </Button>
                }
              />
            )}

            {data?.top_jobs_today.map((job) => <TopJobCard key={job.id} job={job} />)}
          </div>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <CalendarClock className="h-4 w-4" />
                Today’s actions
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {today.isLoading && <Skeleton className="h-24" />}

              {today.data && (
                <>
                  <ul className="space-y-1.5 text-sm">
                    {today.data.summary.map((line) => (
                      <li key={line} className="flex items-start gap-2">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-primary" />
                        {line}
                      </li>
                    ))}
                  </ul>

                  {today.data.overdue.length > 0 && (
                    <div className="rounded-md border border-destructive/30 bg-destructive/5 p-3">
                      <p className="text-xs font-medium text-destructive">Overdue</p>
                      <ul className="mt-1 space-y-1 text-sm">
                        {today.data.overdue.slice(0, 3).map((reminder) => (
                          <li key={reminder.id} className="truncate">
                            {reminder.title}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {today.data.interviews_this_week.length > 0 && (
                    <div className="rounded-md border p-3">
                      <p className="text-xs font-medium">Interviews this week</p>
                      <ul className="mt-1 space-y-1 text-sm">
                        {today.data.interviews_this_week.map((interview) => (
                          <li key={interview.id} className="truncate">
                            {humanize(interview.interview_type)} · {interview.company || 'TBD'}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <Link href="/applications">
                    <Button variant="outline" size="sm" className="w-full">
                      Open pipeline <ArrowRight className="h-3.5 w-3.5" />
                    </Button>
                  </Link>
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Recent activity</CardTitle>
            </CardHeader>
            <CardContent>
              {!data?.recent_events.length && (
                <p className="text-sm text-muted-foreground">No applications tracked yet.</p>
              )}
              <ul className="space-y-2">
                {data?.recent_events.map((event) => (
                  <li key={event.id} className="flex items-center justify-between gap-2 text-sm">
                    <Link
                      href={`/applications/${event.id}`}
                      className="truncate hover:text-primary hover:underline"
                    >
                      {humanize(event.status)}
                    </Link>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {relativeTime(event.updated_at)}
                    </span>
                  </li>
                ))}
              </ul>
              {data?.last_ingestion_at && (
                <p className="mt-3 border-t pt-3 text-xs text-muted-foreground">
                  Last job discovery {relativeTime(data.last_ingestion_at)}
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  )
}
