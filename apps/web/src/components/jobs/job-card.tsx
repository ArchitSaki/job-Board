'use client'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Bookmark,
  BookmarkCheck,
  Building2,
  ExternalLink,
  FileText,
  Layers,
  MapPin,
  Wallet,
} from 'lucide-react'
import Link from 'next/link'
import * as React from 'react'
import { toast } from 'sonner'

import { Badge, Button, Card, ScoreDonut } from '@/components/ui'
import { api } from '@/lib/api'
import type { JobSummary } from '@/lib/types'
import {
  REMOTE_LABELS,
  RECOMMENDATION_STYLES,
  cn,
  formatExperience,
  formatSalary,
  humanize,
  relativeTime,
} from '@/lib/utils'

export function JobCard({ job, compact }: { job: JobSummary; compact?: boolean }) {
  const queryClient = useQueryClient()
  const [saved, setSaved] = React.useState(job.is_saved)

  const toggleSave = useMutation({
    mutationFn: async () => (saved ? api.jobs.unsave(job.id) : api.jobs.save(job.id)),
    onSuccess: () => {
      setSaved((value) => !value)
      toast.success(saved ? 'Removed from saved' : 'Job saved')
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
      void queryClient.invalidateQueries({ queryKey: ['saved-jobs'] })
    },
    onError: () => toast.error('Could not update saved jobs'),
  })

  const track = useMutation({
    mutationFn: () => api.applications.create({ job_id: job.id, status: 'SHORTLISTED' }),
    onSuccess: () => {
      toast.success('Added to your pipeline')
      void queryClient.invalidateQueries({ queryKey: ['applications'] })
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
    onError: () => toast.error('Could not track this job'),
  })

  const match = job.match
  const recommendation = match ? RECOMMENDATION_STYLES[match.recommendation] : null

  return (
    <Card className="group relative overflow-hidden p-4 transition-shadow hover:shadow-md">
      <div className="flex gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={`/jobs/${job.id}`}
              className="truncate text-base font-semibold hover:text-primary hover:underline"
            >
              {job.title}
            </Link>
            {recommendation && (
              <Badge className={cn('border', recommendation.className)}>
                {recommendation.label}
              </Badge>
            )}
            {job.application_status && (
              <Badge variant="secondary">{humanize(job.application_status)}</Badge>
            )}
          </div>

          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <Building2 className="h-3.5 w-3.5" />
              {job.company}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5" />
              {job.location || REMOTE_LABELS[job.remote_type]}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Wallet className="h-3.5 w-3.5" />
              {formatSalary(job.salary_min, job.salary_max, job.salary_currency || 'INR')}
            </span>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <Badge variant="muted">{REMOTE_LABELS[job.remote_type]}</Badge>
            {job.employment_type !== 'UNKNOWN' && (
              <Badge variant="muted">{humanize(job.employment_type)}</Badge>
            )}
            <Badge variant="muted">
              {formatExperience(job.experience_min, job.experience_max)}
            </Badge>
            {job.duplicates && job.duplicates.source_count > 1 ? (
              <Badge variant="outline" className="gap-1">
                <Layers className="h-3 w-3" />
                Found on {job.duplicates.source_count} sources
              </Badge>
            ) : (
              <Badge variant="outline">{job.source}</Badge>
            )}
          </div>

          {!compact && match && (
            <div className="mt-3 space-y-1.5 text-sm">
              {match.strengths.length > 0 && (
                <p className="text-muted-foreground">
                  <span className="font-medium text-success">Why you match: </span>
                  {match.matched_skills.slice(0, 5).join(', ') || match.strengths[0]}
                </p>
              )}
              {match.missing_requirements.length > 0 && (
                <p className="text-muted-foreground">
                  <span className="font-medium text-warning">Missing: </span>
                  {match.missing_requirements.slice(0, 4).join(', ')}
                </p>
              )}
              {match.concerns.length > 0 && (
                <p className="text-muted-foreground">
                  <span className="font-medium text-destructive">Concern: </span>
                  {match.concerns[0]}
                </p>
              )}
            </div>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => toggleSave.mutate()}>
              {saved ? (
                <>
                  <BookmarkCheck className="h-3.5 w-3.5" /> Saved
                </>
              ) : (
                <>
                  <Bookmark className="h-3.5 w-3.5" /> Save
                </>
              )}
            </Button>

            <Link href={`/jobs/${job.id}?tailor=1`}>
              <Button size="sm" variant="outline">
                <FileText className="h-3.5 w-3.5" /> Tailor resume
              </Button>
            </Link>

            {!job.application_id && (
              <Button size="sm" variant="secondary" onClick={() => track.mutate()} loading={track.isPending}>
                Track
              </Button>
            )}

            {job.application_url && (
              <a href={job.application_url} target="_blank" rel="noopener noreferrer">
                <Button size="sm">
                  Apply <ExternalLink className="h-3.5 w-3.5" />
                </Button>
              </a>
            )}

            <span className="ml-auto text-xs text-muted-foreground">
              {relativeTime(job.posting_date ?? job.created_at)}
            </span>
          </div>
        </div>

        {match && (
          <div className="flex flex-col items-center gap-1">
            <ScoreDonut score={match.match_score} label="match" />
          </div>
        )}
      </div>
    </Card>
  )
}

export function JobCardSkeleton() {
  return (
    <Card className="p-4">
      <div className="flex gap-4">
        <div className="flex-1 space-y-3">
          <div className="skeleton h-5 w-2/3" />
          <div className="skeleton h-4 w-1/2" />
          <div className="flex gap-2">
            <div className="skeleton h-5 w-20 rounded-full" />
            <div className="skeleton h-5 w-24 rounded-full" />
            <div className="skeleton h-5 w-16 rounded-full" />
          </div>
          <div className="skeleton h-8 w-64" />
        </div>
        <div className="skeleton h-14 w-14 rounded-full" />
      </div>
    </Card>
  )
}
