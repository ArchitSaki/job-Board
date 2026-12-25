'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  Bookmark,
  BookmarkCheck,
  Building2,
  CalendarDays,
  CheckCircle2,
  ExternalLink,
  FileText,
  Layers,
  MapPin,
  Sparkles,
  Wallet,
  XCircle,
} from 'lucide-react'
import Link from 'next/link'
import { useParams, useRouter, useSearchParams } from 'next/navigation'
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
  ConfirmDialog,
  ErrorState,
  Progress,
  ScoreDonut,
  Select,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { ApplicationStatus } from '@/lib/types'
import {
  RECOMMENDATION_STYLES,
  REMOTE_LABELS,
  cn,
  formatDate,
  formatExperience,
  formatSalary,
  humanize,
  scoreColor,
} from '@/lib/utils'

const STATUS_OPTIONS: ApplicationStatus[] = [
  'SAVED',
  'SHORTLISTED',
  'RESUME_READY',
  'APPLIED',
  'OA',
  'INTERVIEW',
  'TECHNICAL_INTERVIEW',
  'HR_INTERVIEW',
  'OFFER',
  'REJECTED',
  'WITHDRAWN',
  'ON_HOLD',
]

const COMPONENT_LABELS: Record<string, string> = {
  skills: 'Technical skills',
  experience: 'Experience',
  role: 'Role alignment',
  education: 'Education eligibility',
  location: 'Location',
  salary: 'Salary',
  preference: 'Career preference',
  semantic: 'Semantic similarity',
}

export default function JobDetailPage() {
  const params = useParams<{ id: string }>()
  const searchParams = useSearchParams()
  const router = useRouter()
  const queryClient = useQueryClient()
  const jobId = params.id

  const [note, setNote] = React.useState('')
  const [applyOpen, setApplyOpen] = React.useState(false)

  const job = useQuery({ queryKey: ['job', jobId], queryFn: () => api.jobs.get(jobId) })

  const analyze = useMutation({
    mutationFn: () => api.jobs.analyze(jobId, true),
    onSuccess: () => {
      toast.success('Job description re-analysed')
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const rescore = useMutation({
    mutationFn: () => api.jobs.match(jobId),
    onSuccess: () => {
      toast.success('Match recalculated')
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const toggleSave = useMutation({
    mutationFn: () => (job.data?.is_saved ? api.jobs.unsave(jobId) : api.jobs.save(jobId)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
    },
  })

  const tailor = useMutation({
    mutationFn: () => api.resumes.tailorSync({ job_id: jobId }),
    onSuccess: (version) => {
      toast.success('Tailored resume drafted', {
        description: `Compatibility ${version.ats_score?.toFixed(0) ?? '—'}/100. Review and approve it before exporting.`,
      })
      router.push(`/resumes/${version.id}`)
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const track = useMutation({
    mutationFn: (status: ApplicationStatus) =>
      job.data?.application_id
        ? api.applications.update(job.data.application_id, { status })
        : api.applications.create({ job_id: jobId, status }),
    onSuccess: () => {
      toast.success('Pipeline updated')
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
      void queryClient.invalidateQueries({ queryKey: ['applications'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const addNote = useMutation({
    mutationFn: async () => {
      let applicationId = job.data?.application_id
      if (!applicationId) {
        applicationId = (await api.applications.create({ job_id: jobId })).id
      }
      return api.applications.addNote(applicationId, note)
    },
    onSuccess: () => {
      toast.success('Note added')
      setNote('')
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const markApplied = useMutation({
    mutationFn: async () => {
      let applicationId = job.data?.application_id
      if (!applicationId) {
        applicationId = (await api.applications.create({ job_id: jobId })).id
      }
      return api.applications.markApplied(applicationId)
    },
    onSuccess: () => {
      toast.success('Marked as applied')
      setApplyOpen(false)
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
      void queryClient.invalidateQueries({ queryKey: ['applications'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  // Deep link from "Tailor resume" buttons elsewhere in the app.
  React.useEffect(() => {
    if (searchParams.get('tailor') === '1' && job.data && !tailor.isPending && !tailor.isSuccess) {
      tailor.mutate()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data])

  if (job.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-32" />
        <Skeleton className="h-96" />
      </div>
    )
  }

  if (job.isError || !job.data) {
    return <ErrorState message={(job.error as Error)?.message} onRetry={() => void job.refetch()} />
  }

  const data = job.data
  const match = data.match
  const analysis = data.analysis
  const recommendation = match ? RECOMMENDATION_STYLES[match.recommendation] : null

  return (
    <>
      <Link
        href="/jobs"
        className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back to jobs
      </Link>

      <PageHeader
        title={data.title}
        description={`${data.company}${data.department ? ` · ${data.department}` : ''}`}
        actions={
          <>
            <Button variant="outline" onClick={() => toggleSave.mutate()}>
              {data.is_saved ? (
                <>
                  <BookmarkCheck className="h-4 w-4" /> Saved
                </>
              ) : (
                <>
                  <Bookmark className="h-4 w-4" /> Save
                </>
              )}
            </Button>
            <Button variant="outline" onClick={() => tailor.mutate()} loading={tailor.isPending}>
              <FileText className="h-4 w-4" /> Tailor resume
            </Button>
            {data.application_url && (
              <a href={data.application_url} target="_blank" rel="noopener noreferrer">
                <Button>
                  Apply on site <ExternalLink className="h-4 w-4" />
                </Button>
              </a>
            )}
          </>
        }
      />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card>
            <CardContent className="pt-5">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <div>
                  <p className="text-xs text-muted-foreground">Company</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-sm font-medium">
                    <Building2 className="h-3.5 w-3.5" /> {data.company}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Location</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-sm font-medium">
                    <MapPin className="h-3.5 w-3.5" /> {data.location || '—'}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Salary</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-sm font-medium">
                    <Wallet className="h-3.5 w-3.5" />
                    {formatSalary(data.salary_min, data.salary_max, data.salary_currency || 'INR')}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Experience</p>
                  <p className="mt-0.5 text-sm font-medium">
                    {formatExperience(data.experience_min, data.experience_max)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Work mode</p>
                  <p className="mt-0.5 text-sm font-medium">{REMOTE_LABELS[data.remote_type]}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Type</p>
                  <p className="mt-0.5 text-sm font-medium">{humanize(data.employment_type)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Source</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-sm font-medium">
                    {data.duplicates && data.duplicates.source_count > 1 ? (
                      <>
                        <Layers className="h-3.5 w-3.5" />
                        {data.duplicates.source_count} sources
                      </>
                    ) : (
                      data.source
                    )}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Posted</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-sm font-medium">
                    <CalendarDays className="h-3.5 w-3.5" />
                    {formatDate(data.posting_date ?? data.created_at)}
                  </p>
                </div>
              </div>

              {data.duplicates && data.duplicates.source_count > 1 && (
                <p className="mt-4 rounded-md bg-muted/60 p-3 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">
                    Found on {data.duplicates.sources.join(', ')}.
                  </span>{' '}
                  Matched because: {data.duplicates.reason}
                </p>
              )}
            </CardContent>
          </Card>

          <Tabs defaultValue="description">
            <TabsList>
              <TabsTrigger value="description">Job description</TabsTrigger>
              <TabsTrigger value="analysis">JD analysis</TabsTrigger>
              <TabsTrigger value="notes">Notes</TabsTrigger>
            </TabsList>

            <TabsContent value="description">
              <Card>
                <CardContent className="pt-5">
                  <div className="whitespace-pre-wrap text-sm leading-relaxed text-foreground/90">
                    {data.description || 'No description was provided by the source.'}
                  </div>
                  {data.source_url && (
                    <a
                      href={data.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-4 inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
                    >
                      View the original posting <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="analysis">
              <Card>
                <CardHeader className="flex-row items-center justify-between space-y-0">
                  <div>
                    <CardTitle className="text-base">Structured JD analysis</CardTitle>
                    {analysis && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        Produced by{' '}
                        <span className="font-medium">
                          {analysis.analyzer === 'heuristic'
                            ? 'deterministic extraction'
                            : analysis.analyzer}
                        </span>
                        {analysis.model && ` · ${analysis.model}`}
                      </p>
                    )}
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => analyze.mutate()}
                    loading={analyze.isPending}
                  >
                    Re-analyse
                  </Button>
                </CardHeader>
                <CardContent className="space-y-4">
                  {!analysis && (
                    <p className="text-sm text-muted-foreground">
                      Not analysed yet — run the analysis to extract requirements.
                    </p>
                  )}

                  {analysis && (
                    <>
                      {analysis.role_type.length > 0 && (
                        <Section title="Role type">
                          {analysis.role_type.map((role) => (
                            <Badge key={role} variant="secondary">
                              {role}
                            </Badge>
                          ))}
                        </Section>
                      )}
                      {analysis.required_skills.length > 0 && (
                        <Section title="Required skills">
                          {analysis.required_skills.map((skill) => (
                            <Badge
                              key={skill}
                              variant={
                                match?.matched_skills.includes(skill) ? 'success' : 'destructive'
                              }
                            >
                              {skill}
                            </Badge>
                          ))}
                        </Section>
                      )}
                      {analysis.preferred_skills.length > 0 && (
                        <Section title="Preferred skills">
                          {analysis.preferred_skills.map((skill) => (
                            <Badge key={skill} variant="muted">
                              {skill}
                            </Badge>
                          ))}
                        </Section>
                      )}
                      {analysis.responsibilities.length > 0 && (
                        <div>
                          <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            Responsibilities
                          </p>
                          <ul className="list-inside list-disc space-y-1 text-sm text-foreground/90">
                            {analysis.responsibilities.slice(0, 10).map((item) => (
                              <li key={item}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {analysis.education_requirements.length > 0 && (
                        <Section title="Education">
                          {analysis.education_requirements.map((item) => (
                            <Badge key={item} variant="muted">
                              {item}
                            </Badge>
                          ))}
                        </Section>
                      )}
                      {analysis.graduation_requirements.length > 0 && (
                        <Section title="Batch eligibility">
                          {analysis.graduation_requirements.map((item) => (
                            <Badge key={item} variant="warning">
                              {item}
                            </Badge>
                          ))}
                        </Section>
                      )}
                    </>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="notes">
              <Card>
                <CardContent className="space-y-3 pt-5">
                  <Textarea
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    placeholder="Referral contact, recruiter name, prep notes…"
                  />
                  <Button
                    size="sm"
                    disabled={!note.trim()}
                    loading={addNote.isPending}
                    onClick={() => addNote.mutate()}
                  >
                    Add note
                  </Button>
                  {data.application_id && (
                    <Link
                      href={`/applications/${data.application_id}`}
                      className="block text-sm text-primary hover:underline"
                    >
                      View full application timeline →
                    </Link>
                  )}
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4 text-primary" /> Your match
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {!match && (
                <div className="space-y-3">
                  <p className="text-sm text-muted-foreground">
                    This job has not been scored against your profile yet.
                  </p>
                  <Button size="sm" onClick={() => rescore.mutate()} loading={rescore.isPending}>
                    Calculate match
                  </Button>
                </div>
              )}

              {match && (
                <>
                  <div className="flex items-center gap-4">
                    <ScoreDonut score={match.match_score} size={76} />
                    <div>
                      <p className={cn('text-2xl font-semibold', scoreColor(match.match_score))}>
                        {match.match_score.toFixed(0)}
                        <span className="text-base font-normal text-muted-foreground">/100</span>
                      </p>
                      {recommendation && (
                        <Badge className={cn('mt-1 border', recommendation.className)}>
                          {recommendation.label}
                        </Badge>
                      )}
                      <p className="mt-1 text-xs text-muted-foreground">
                        Confidence {(match.confidence * 100).toFixed(0)}% ·{' '}
                        {match.scorer === 'hybrid-deterministic' ? 'rule-based' : 'rule + LLM'}
                      </p>
                    </div>
                  </div>

                  <p className="text-sm leading-relaxed text-foreground/90">{match.explanation}</p>

                  <div className="space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Score breakdown
                    </p>
                    {Object.entries(match.component_scores)
                      .filter(([key]) => key in COMPONENT_LABELS)
                      .map(([key, value]) => (
                        <div key={key} className="space-y-1">
                          <div className="flex items-center justify-between text-xs">
                            <span className="text-muted-foreground">
                              {COMPONENT_LABELS[key]}
                              {match.weights_used[key] !== undefined &&
                                ` · ${(match.weights_used[key] * 100).toFixed(0)}%`}
                            </span>
                            <span className="font-medium tabular-nums">
                              {(value * 100).toFixed(0)}
                            </span>
                          </div>
                          <Progress value={value * 100} className="h-1.5" />
                        </div>
                      ))}
                  </div>

                  {match.strengths.length > 0 && (
                    <div>
                      <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                        Why you match
                      </p>
                      <ul className="space-y-1 text-sm">
                        {match.strengths.slice(0, 6).map((item) => (
                          <li key={item} className="flex items-start gap-2">
                            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />
                            {item}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {match.missing_requirements.length > 0 && (
                    <div>
                      <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                        Missing requirements
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {match.missing_requirements.map((item) => (
                          <Badge key={item} variant="destructive">
                            {item}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {match.concerns.length > 0 && (
                    <div>
                      <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                        Concerns
                      </p>
                      <ul className="space-y-1 text-sm">
                        {match.concerns.map((item) => (
                          <li key={item} className="flex items-start gap-2">
                            <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
                            {item}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <Button
                    size="sm"
                    variant="outline"
                    className="w-full"
                    onClick={() => rescore.mutate()}
                    loading={rescore.isPending}
                  >
                    Recalculate
                  </Button>
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Application status</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <Select
                value={data.application_status ?? ''}
                onChange={(event) => track.mutate(event.target.value as ApplicationStatus)}
              >
                <option value="" disabled>
                  Not tracked
                </option>
                {STATUS_OPTIONS.map((status) => (
                  <option key={status} value={status}>
                    {humanize(status)}
                  </option>
                ))}
              </Select>

              <Button
                variant="success"
                className="w-full"
                onClick={() => setApplyOpen(true)}
                disabled={data.application_status === 'APPLIED'}
              >
                <CheckCircle2 className="h-4 w-4" />
                {data.application_status === 'APPLIED' ? 'Already applied' : 'I applied to this'}
              </Button>

              <p className="text-xs text-muted-foreground">
                JobPilot never submits applications for you. Apply on the employer’s site, then
                record it here.
              </p>
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={applyOpen}
        onOpenChange={setApplyOpen}
        title="Confirm you applied"
        description={
          <span>
            This only records that <strong>you</strong> submitted the application on the employer’s
            site. JobPilot does not submit anything on your behalf.
          </span>
        }
        confirmLabel="Yes, I applied"
        loading={markApplied.isPending}
        onConfirm={() => markApplied.mutate()}
      />
    </>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {title}
      </p>
      <div className="flex flex-wrap gap-1.5">{children}</div>
    </div>
  )
}
