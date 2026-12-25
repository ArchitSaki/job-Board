'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, FileText, RefreshCw, ShieldCheck, Upload } from 'lucide-react'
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorState,
  Input,
  Skeleton,
} from '@/components/ui'
import { api } from '@/lib/api'
import { humanize, relativeTime, scoreColor } from '@/lib/utils'

export default function ResumesPage() {
  const queryClient = useQueryClient()
  const [uploadOpen, setUploadOpen] = React.useState(false)
  const [file, setFile] = React.useState<File | null>(null)
  const [suggestions, setSuggestions] = React.useState<{
    suggestions: Record<string, unknown>
    warnings: string[]
    notice: string
  } | null>(null)

  const master = useQuery({ queryKey: ['resume-master'], queryFn: api.resumes.master })
  const versions = useQuery({ queryKey: ['resume-versions'], queryFn: () => api.resumes.versions() })
  const stats = useQuery({ queryKey: ['resume-stats'], queryFn: api.resumes.stats })

  const regenerate = useMutation({
    mutationFn: api.resumes.generateMaster,
    onSuccess: () => {
      toast.success('Master resume rebuilt from your profile')
      void queryClient.invalidateQueries({ queryKey: ['resume-master'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const upload = useMutation({
    mutationFn: () => api.resumes.upload(file!),
    onSuccess: (result) => {
      setSuggestions(result)
      toast.success('Resume parsed')
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const exportMaster = useMutation({
    mutationFn: (format: 'pdf' | 'docx') => api.resumes.exportMaster(format),
    onSuccess: () => toast.success('Downloaded'),
    onError: (error: Error) => toast.error(error.message),
  })

  const document = master.data?.content

  return (
    <>
      <PageHeader
        title="Resumes"
        description="Your master resume is generated from your profile. Tailored versions are created per job and must be approved before export."
        actions={
          <>
            <Button variant="outline" onClick={() => setUploadOpen(true)}>
              <Upload className="h-4 w-4" /> Upload resume
            </Button>
            <Button onClick={() => regenerate.mutate()} loading={regenerate.isPending}>
              <RefreshCw className="h-4 w-4" /> Rebuild master
            </Button>
          </>
        }
      />

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Card className="p-4">
          <p className="text-xs uppercase tracking-wide text-muted-foreground">Tailored versions</p>
          <p className="mt-1 text-2xl font-semibold">{stats.data?.total_versions ?? 0}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs uppercase tracking-wide text-muted-foreground">Approved</p>
          <p className="mt-1 text-2xl font-semibold">{stats.data?.approved_versions ?? 0}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs uppercase tracking-wide text-muted-foreground">
            Avg. compatibility
          </p>
          <p className="mt-1 text-2xl font-semibold">
            {stats.data?.average_ats_score != null
              ? stats.data.average_ats_score.toFixed(0)
              : '—'}
          </p>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <h2 className="mb-3 text-lg font-semibold">Tailored versions</h2>

          {versions.isError && (
            <ErrorState
              message={(versions.error as Error).message}
              onRetry={() => void versions.refetch()}
            />
          )}

          {versions.isLoading && (
            <div className="space-y-3">
              {Array.from({ length: 3 }).map((_, index) => (
                <Skeleton key={index} className="h-24" />
              ))}
            </div>
          )}

          {versions.data?.length === 0 && (
            <EmptyState
              icon={FileText}
              title="No tailored resumes yet"
              description="Open a job and choose “Tailor resume” — JobPilot reorders and rewords your verified experience for that specific posting."
              action={
                <Link href="/jobs">
                  <Button>Find a job to tailor for</Button>
                </Link>
              }
            />
          )}

          <div className="space-y-3">
            {versions.data?.map((version) => (
              <Card key={version.id} className="p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <Link
                      href={`/resumes/${version.id}`}
                      className="font-medium hover:text-primary hover:underline"
                    >
                      {version.label || `Version ${version.version_number}`}
                    </Link>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                      <Badge
                        variant={
                          version.status === 'APPROVED' || version.status === 'EXPORTED'
                            ? 'success'
                            : 'muted'
                        }
                      >
                        {humanize(version.status)}
                      </Badge>
                      <Badge variant="outline">v{version.version_number}</Badge>
                      <Badge variant="muted">
                        {version.generator === 'heuristic' ? 'Deterministic' : version.generator}
                      </Badge>
                      {version.rejected_claims.length > 0 && (
                        <Badge variant="warning">
                          {version.rejected_claims.length} claim(s) removed
                        </Badge>
                      )}
                    </div>
                    <p className="mt-1.5 text-xs text-muted-foreground">
                      Created {relativeTime(version.created_at)}
                      {version.approved_at && ` · approved ${relativeTime(version.approved_at)}`}
                    </p>
                  </div>

                  {version.ats_score != null && (
                    <div className="text-right">
                      <p className={`text-xl font-semibold ${scoreColor(version.ats_score)}`}>
                        {version.ats_score.toFixed(0)}
                      </p>
                      <p className="text-[11px] text-muted-foreground">compatibility</p>
                    </div>
                  )}
                </div>
              </Card>
            ))}
          </div>
        </div>

        <Card className="h-fit">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldCheck className="h-4 w-4 text-success" /> Master resume
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {master.isLoading && <Skeleton className="h-32" />}

            {document && (
              <>
                <div className="rounded-md border p-3 text-sm">
                  <p className="font-medium">{document.header.name || 'Unnamed'}</p>
                  <p className="text-xs text-muted-foreground">{document.header.email}</p>
                  <dl className="mt-3 space-y-1 text-xs">
                    <Row label="Experience entries" value={document.experiences.length} />
                    <Row label="Projects" value={document.projects.length} />
                    <Row label="Education" value={document.education.length} />
                    <Row
                      label="Skills"
                      value={document.skill_groups.reduce(
                        (total, group) => total + group.skills.length,
                        0,
                      )}
                    />
                  </dl>
                </div>

                <p className="text-xs text-muted-foreground">
                  Every line here comes from your profile. Edit your profile to change it.
                </p>

                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    className="flex-1"
                    onClick={() => exportMaster.mutate('pdf')}
                    loading={exportMaster.isPending && exportMaster.variables === 'pdf'}
                  >
                    <Download className="h-3.5 w-3.5" /> PDF
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="flex-1"
                    onClick={() => exportMaster.mutate('docx')}
                    loading={exportMaster.isPending && exportMaster.variables === 'docx'}
                  >
                    <Download className="h-3.5 w-3.5" /> DOCX
                  </Button>
                </div>

                <Link href="/profile">
                  <Button variant="ghost" size="sm" className="w-full">
                    Edit profile
                  </Button>
                </Link>
              </>
            )}
          </CardContent>
        </Card>
      </div>

      <Dialog
        open={uploadOpen}
        onOpenChange={(open) => {
          setUploadOpen(open)
          if (!open) {
            setFile(null)
            setSuggestions(null)
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Upload an existing resume</DialogTitle>
            <DialogDescription>
              JobPilot extracts details as <strong>suggestions</strong>. Nothing is written to your
              profile automatically — your profile stays the source of truth.
            </DialogDescription>
          </DialogHeader>

          {!suggestions && (
            <div className="space-y-3">
              <Input
                type="file"
                accept=".pdf,.docx,.txt"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              <p className="text-xs text-muted-foreground">PDF, DOCX or TXT up to 10 MB.</p>
            </div>
          )}

          {suggestions && (
            <div className="space-y-3 text-sm">
              <div className="rounded-md border p-3">
                <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Extracted
                </p>
                <dl className="space-y-1">
                  {Object.entries(suggestions.suggestions)
                    .filter(([, value]) => value !== null && value !== '' && !Array.isArray(value))
                    .map(([key, value]) => (
                      <div key={key} className="flex justify-between gap-3">
                        <dt className="text-muted-foreground">{humanize(key)}</dt>
                        <dd className="truncate text-right font-medium">{String(value)}</dd>
                      </div>
                    ))}
                </dl>
                {Array.isArray(suggestions.suggestions.skills) && (
                  <div className="mt-2">
                    <p className="text-muted-foreground">Skills found</p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {(suggestions.suggestions.skills as string[]).slice(0, 20).map((skill) => (
                        <Badge key={skill} variant="muted">
                          {skill}
                        </Badge>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {suggestions.warnings.length > 0 && (
                <ul className="list-inside list-disc space-y-1 rounded-md border border-warning/30 bg-warning/5 p-3 text-xs text-muted-foreground">
                  {suggestions.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              )}

              <p className="text-xs text-muted-foreground">{suggestions.notice}</p>
            </div>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => setUploadOpen(false)}>
              Close
            </Button>
            {!suggestions ? (
              <Button disabled={!file} loading={upload.isPending} onClick={() => upload.mutate()}>
                Parse resume
              </Button>
            ) : (
              <Link href="/profile">
                <Button>Go to profile to confirm</Button>
              </Link>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Row({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="flex justify-between">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular-nums">{value}</dd>
    </div>
  )
}
