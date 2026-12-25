'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import Link from 'next/link'
import { useParams } from 'next/navigation'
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
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { ResumeDocument } from '@/lib/types'
import { humanize, relativeTime, scoreColor } from '@/lib/utils'

function ResumePreview({ document }: { document: ResumeDocument }) {
  const header = document.header

  return (
    <div className="rounded-lg border bg-background p-6 text-sm leading-relaxed shadow-sm">
      <div className="border-b pb-3 text-center">
        <h2 className="text-xl font-bold tracking-tight">{header.name}</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          {[header.email, header.phone, header.location].filter(Boolean).join(' • ')}
        </p>
        <p className="text-xs text-muted-foreground">
          {[header.linkedin_url, header.github_url, header.portfolio_url]
            .filter(Boolean)
            .join(' • ')}
        </p>
      </div>

      {document.section_order.map((section) => {
        if (section === 'summary' && document.summary?.text) {
          return (
            <Section key={section} title="Summary">
              <p>{document.summary.text}</p>
            </Section>
          )
        }

        if (section === 'skills' && document.skill_groups.length > 0) {
          return (
            <Section key={section} title="Skills">
              {document.skill_groups.map((group) => (
                <p key={group.category}>
                  <span className="font-semibold">{group.category}:</span>{' '}
                  {group.skills.join(', ')}
                </p>
              ))}
            </Section>
          )
        }

        if (section === 'experience' && document.experiences.length > 0) {
          return (
            <Section key={section} title="Experience">
              {document.experiences.map((item) => (
                <div key={item.source_id} className="mb-3 last:mb-0">
                  <p>
                    <span className="font-semibold">{item.title}</span> — {item.company}
                    {(item.start_date || item.end_date) && (
                      <span className="text-xs text-muted-foreground">
                        {' '}
                        ({[item.location, [item.start_date, item.end_date].filter(Boolean).join(' – ')]
                          .filter(Boolean)
                          .join(' • ')}
                        )
                      </span>
                    )}
                  </p>
                  <ul className="ml-4 list-disc">
                    {item.bullets.map((bullet, index) => (
                      <li key={index}>{bullet.text}</li>
                    ))}
                  </ul>
                  {item.technologies.length > 0 && (
                    <p className="text-xs italic text-muted-foreground">
                      Technologies: {item.technologies.join(', ')}
                    </p>
                  )}
                </div>
              ))}
            </Section>
          )
        }

        if (section === 'projects' && document.projects.length > 0) {
          return (
            <Section key={section} title="Projects">
              {document.projects.map((item) => (
                <div key={item.source_id} className="mb-3 last:mb-0">
                  <p className="font-semibold">{item.name}</p>
                  {item.description && <p>{item.description}</p>}
                  <ul className="ml-4 list-disc">
                    {item.bullets.map((bullet, index) => (
                      <li key={index}>{bullet.text}</li>
                    ))}
                  </ul>
                  {item.technologies.length > 0 && (
                    <p className="text-xs italic text-muted-foreground">
                      Technologies: {item.technologies.join(', ')}
                    </p>
                  )}
                </div>
              ))}
            </Section>
          )
        }

        if (section === 'education' && document.education.length > 0) {
          return (
            <Section key={section} title="Education">
              {document.education.map((item) => (
                <div key={item.source_id}>
                  <p>
                    <span className="font-semibold">
                      {[item.degree, item.branch].filter(Boolean).join(' ')}
                    </span>
                    {item.college && ` — ${item.college}`}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {[
                      item.graduation_year && `Graduating ${item.graduation_year}`,
                      item.cgpa && `CGPA ${item.cgpa}/${item.cgpa_scale}`,
                      item.location,
                    ]
                      .filter(Boolean)
                      .join(' • ')}
                  </p>
                </div>
              ))}
            </Section>
          )
        }

        if (section === 'certifications' && document.certifications.length > 0) {
          return (
            <Section key={section} title="Certifications">
              <ul className="ml-4 list-disc">
                {document.certifications.map((item) => (
                  <li key={item.source_id}>
                    {[item.name, item.issuer, item.issue_date].filter(Boolean).join(' — ')}
                  </li>
                ))}
              </ul>
            </Section>
          )
        }

        if (section === 'achievements' && document.achievements.length > 0) {
          return (
            <Section key={section} title="Achievements">
              <ul className="ml-4 list-disc">
                {document.achievements.map((item) => (
                  <li key={item.source_id}>
                    {item.title}
                    {item.description && ` — ${item.description}`}
                  </li>
                ))}
              </ul>
            </Section>
          )
        }

        return null
      })}
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mt-4">
      <h3 className="mb-1 border-b pb-0.5 text-xs font-bold uppercase tracking-wider">{title}</h3>
      {children}
    </div>
  )
}

export default function ResumeVersionPage() {
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const [approveOpen, setApproveOpen] = React.useState(false)

  const version = useQuery({
    queryKey: ['resume-version', id],
    queryFn: () => api.resumes.version(id),
  })

  const approve = useMutation({
    mutationFn: () => api.resumes.approveVersion(id),
    onSuccess: () => {
      setApproveOpen(false)
      toast.success('Approved — you can now export this resume')
      void queryClient.invalidateQueries({ queryKey: ['resume-version', id] })
      void queryClient.invalidateQueries({ queryKey: ['resume-versions'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const exportFile = useMutation({
    mutationFn: (format: 'pdf' | 'docx' | 'txt') => api.resumes.exportVersion(id, format),
    onSuccess: () => {
      toast.success('Downloaded')
      void queryClient.invalidateQueries({ queryKey: ['resume-version', id] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  if (version.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-1/2" />
        <Skeleton className="h-96" />
      </div>
    )
  }

  if (version.isError || !version.data) {
    return (
      <ErrorState
        message={(version.error as Error)?.message}
        onRetry={() => void version.refetch()}
      />
    )
  }

  const data = version.data
  const report = data.ats_report
  const approved = Boolean(data.approved_at)

  return (
    <>
      <Link
        href="/resumes"
        className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back to resumes
      </Link>

      <PageHeader
        title={data.label || `Version ${data.version_number}`}
        description={`Generated ${relativeTime(data.created_at)} · ${
          data.generator === 'heuristic' ? 'deterministic tailoring' : `${data.generator} ${data.model}`
        }`}
        badge={humanize(data.status)}
        actions={
          <>
            {!approved && (
              <Button onClick={() => setApproveOpen(true)}>
                <CheckCircle2 className="h-4 w-4" /> Review &amp; approve
              </Button>
            )}
            <Button
              variant="outline"
              disabled={!approved}
              title={approved ? undefined : 'Approve this version before exporting'}
              onClick={() => exportFile.mutate('pdf')}
              loading={exportFile.isPending && exportFile.variables === 'pdf'}
            >
              <Download className="h-4 w-4" /> PDF
            </Button>
            <Button
              variant="outline"
              disabled={!approved}
              onClick={() => exportFile.mutate('docx')}
              loading={exportFile.isPending && exportFile.variables === 'docx'}
            >
              <Download className="h-4 w-4" /> DOCX
            </Button>
          </>
        }
      />

      {!approved && (
        <Card className="mb-4 border-warning/40 bg-warning/5">
          <CardContent className="flex items-start gap-3 pt-5">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" />
            <div>
              <p className="font-medium">Review before you use this</p>
              <p className="mt-1 text-sm text-muted-foreground">
                This is a draft. Read every line and confirm it reflects your real experience —
                export is blocked until you approve it.
              </p>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Tabs defaultValue="preview">
            <TabsList>
              <TabsTrigger value="preview">Preview</TabsTrigger>
              <TabsTrigger value="changes">Changes</TabsTrigger>
              <TabsTrigger value="provenance">Provenance</TabsTrigger>
            </TabsList>

            <TabsContent value="preview">
              <ResumePreview document={data.content} />
            </TabsContent>

            <TabsContent value="changes">
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">What was changed for this job</CardTitle>
                </CardHeader>
                <CardContent>
                  {data.changes.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No changes recorded.</p>
                  ) : (
                    <ul className="space-y-2 text-sm">
                      {data.changes.map((change, index) => (
                        <li key={index} className="flex items-start gap-2">
                          <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
                          {change}
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="provenance">
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <ShieldCheck className="h-4 w-4 text-success" />
                    Every claim traced to your profile
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  <p className="text-sm text-muted-foreground">
                    Each line below was verified against a specific entry in your candidate
                    profile. Anything that could not be traced was removed automatically.
                  </p>

                  <div className="space-y-2">
                    {data.provenance.map((entry, index) => (
                      <div key={index} className="rounded-md border p-2.5 text-sm">
                        <p>{entry.text}</p>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <Badge variant="success">
                            <ShieldCheck className="mr-1 h-3 w-3" />
                            {humanize(entry.source_type)}
                          </Badge>
                          {entry.section && <Badge variant="muted">{entry.section}</Badge>}
                          <span className="text-[11px] text-muted-foreground">
                            {entry.similarity.toFixed(0)}% match to source
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Resume compatibility</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {data.ats_score != null && (
                <div className="flex items-center gap-4">
                  <ScoreDonut score={data.ats_score} size={72} />
                  <div>
                    <p className={`text-2xl font-semibold ${scoreColor(data.ats_score)}`}>
                      {data.ats_score.toFixed(0)}
                      <span className="text-base font-normal text-muted-foreground">/100</span>
                    </p>
                    <p className="text-xs text-muted-foreground">estimated compatibility</p>
                  </div>
                </div>
              )}

              {report.keyword_score !== undefined && (
                <div className="space-y-2">
                  {[
                    ['Keyword coverage', report.keyword_score],
                    ['Section completeness', report.section_score],
                    ['Formatting', report.formatting_score],
                    ['Experience relevance', report.experience_relevance],
                    ['Skills relevance', report.skills_relevance],
                  ].map(([label, value]) => (
                    <div key={String(label)} className="space-y-1">
                      <div className="flex justify-between text-xs">
                        <span className="text-muted-foreground">{label}</span>
                        <span className="font-medium tabular-nums">
                          {Number(value ?? 0).toFixed(0)}
                        </span>
                      </div>
                      <Progress value={Number(value ?? 0)} className="h-1.5" />
                    </div>
                  ))}
                </div>
              )}

              {report.missing_keywords && report.missing_keywords.length > 0 && (
                <div>
                  <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Missing keywords
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {report.missing_keywords.slice(0, 12).map((keyword) => (
                      <Badge
                        key={keyword.keyword}
                        variant={keyword.kind === 'required' ? 'destructive' : 'muted'}
                      >
                        {keyword.keyword}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}

              {report.suggestions && report.suggestions.length > 0 && (
                <div>
                  <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Suggestions
                  </p>
                  <ul className="space-y-1.5 text-sm text-muted-foreground">
                    {report.suggestions.slice(0, 6).map((suggestion, index) => (
                      <li key={index}>• {suggestion}</li>
                    ))}
                  </ul>
                </div>
              )}

              <p className="border-t pt-3 text-[11px] leading-relaxed text-muted-foreground">
                {report.disclaimer ??
                  'This is a resume compatibility estimate based on keyword, section and formatting analysis. It does not reproduce any specific employer’s ATS.'}
              </p>
            </CardContent>
          </Card>

          <Card className={data.rejected_claims.length > 0 ? 'border-warning/40' : undefined}>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <ShieldAlert className="h-4 w-4 text-warning" />
                Safety report
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {data.rejected_claims.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No unverifiable claims were produced. Every line traces back to your profile.
                </p>
              ) : (
                <>
                  <p className="text-sm text-muted-foreground">
                    {data.rejected_claims.length} claim(s) were removed because they could not be
                    traced to your profile:
                  </p>
                  <div className="space-y-2">
                    {data.rejected_claims.map((claim, index) => (
                      <div
                        key={index}
                        className="rounded-md border border-warning/30 bg-warning/5 p-2.5 text-sm"
                      >
                        <p className="line-through opacity-70">{claim.text}</p>
                        <p className="mt-1 text-xs text-warning">{claim.reason}</p>
                        {claim.closest_source && (
                          <p className="mt-1 text-[11px] text-muted-foreground">
                            Closest profile entry: “{claim.closest_source}”
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={approveOpen}
        onOpenChange={setApproveOpen}
        title="Approve this resume?"
        description="Confirm that you have read it and that every statement is accurate. Approval unlocks PDF and DOCX export."
        confirmLabel="I've reviewed it — approve"
        loading={approve.isPending}
        onConfirm={() => approve.mutate()}
      />
    </>
  )
}
