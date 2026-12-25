'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  CalendarPlus,
  CheckCircle2,
  ExternalLink,
  FileText,
  MessageSquarePlus,
  Trash2,
} from 'lucide-react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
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
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  ErrorState,
  Input,
  Label,
  Select,
  Skeleton,
  Textarea,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { ApplicationStatus, InterviewType } from '@/lib/types'
import { STATUS_STYLES, formatDateTime, humanize, relativeTime } from '@/lib/utils'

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

const INTERVIEW_TYPES: InterviewType[] = [
  'HR',
  'TECHNICAL',
  'DSA',
  'SYSTEM_DESIGN',
  'AI_ML',
  'MANAGERIAL',
  'FINAL',
]

export default function ApplicationDetailPage() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const queryClient = useQueryClient()

  const [note, setNote] = React.useState('')
  const [deleteOpen, setDeleteOpen] = React.useState(false)
  const [applyOpen, setApplyOpen] = React.useState(false)
  const [interviewOpen, setInterviewOpen] = React.useState(false)
  const [reminderOpen, setReminderOpen] = React.useState(false)

  const [interviewForm, setInterviewForm] = React.useState({
    interview_type: 'TECHNICAL' as InterviewType,
    scheduled_at: '',
    mode: '',
    interviewer: '',
    preparation_notes: '',
  })
  const [reminderForm, setReminderForm] = React.useState({ title: '', due_at: '', notes: '' })

  const application = useQuery({
    queryKey: ['application', id],
    queryFn: () => api.applications.get(id),
  })

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['application', id] })
    void queryClient.invalidateQueries({ queryKey: ['applications'] })
  }

  const updateStatus = useMutation({
    mutationFn: (status: ApplicationStatus) => api.applications.update(id, { status }),
    onSuccess: () => {
      toast.success('Status updated')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const addNote = useMutation({
    mutationFn: () => api.applications.addNote(id, note),
    onSuccess: () => {
      setNote('')
      toast.success('Note added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const markApplied = useMutation({
    mutationFn: () => api.applications.markApplied(id),
    onSuccess: () => {
      setApplyOpen(false)
      toast.success('Recorded as applied')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: () => api.applications.remove(id),
    onSuccess: () => {
      toast.success('Application removed')
      router.push('/applications')
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const createInterview = useMutation({
    mutationFn: () =>
      api.interviews.create({
        application_id: id,
        company: application.data?.job?.company ?? '',
        role: application.data?.job?.title ?? '',
        interview_type: interviewForm.interview_type,
        scheduled_at: interviewForm.scheduled_at
          ? new Date(interviewForm.scheduled_at).toISOString()
          : null,
        mode: interviewForm.mode,
        interviewer: interviewForm.interviewer,
        preparation_notes: interviewForm.preparation_notes,
      }),
    onSuccess: () => {
      setInterviewOpen(false)
      toast.success('Interview scheduled')
      invalidate()
      void queryClient.invalidateQueries({ queryKey: ['interviews'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const createReminder = useMutation({
    mutationFn: () =>
      api.reminders.create({
        application_id: id,
        title: reminderForm.title,
        due_at: new Date(reminderForm.due_at).toISOString(),
        notes: reminderForm.notes,
        reminder_type: 'APPLICATION_FOLLOW_UP',
      }),
    onSuccess: () => {
      setReminderOpen(false)
      setReminderForm({ title: '', due_at: '', notes: '' })
      toast.success('Reminder set')
      void queryClient.invalidateQueries({ queryKey: ['reminders'] })
      void queryClient.invalidateQueries({ queryKey: ['today-actions'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  if (application.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-1/2" />
        <Skeleton className="h-64" />
      </div>
    )
  }

  if (application.isError || !application.data) {
    return (
      <ErrorState
        message={(application.error as Error)?.message}
        onRetry={() => void application.refetch()}
      />
    )
  }

  const data = application.data
  const job = data.job

  return (
    <>
      <Link
        href="/applications"
        className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back to pipeline
      </Link>

      <PageHeader
        title={job?.title ?? 'Application'}
        description={job?.company}
        actions={
          <>
            <Button variant="outline" onClick={() => setReminderOpen(true)}>
              <CalendarPlus className="h-4 w-4" /> Reminder
            </Button>
            <Button variant="outline" onClick={() => setInterviewOpen(true)}>
              <CalendarPlus className="h-4 w-4" /> Interview
            </Button>
            <Button variant="ghost" onClick={() => setDeleteOpen(true)}>
              <Trash2 className="h-4 w-4" />
            </Button>
          </>
        }
      />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Timeline</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="relative space-y-4 border-l pl-6">
                {data.events.length === 0 && (
                  <li className="text-sm text-muted-foreground">No events yet.</li>
                )}
                {[...data.events].reverse().map((event) => (
                  <li key={event.id} className="relative">
                    <span className="absolute -left-[27px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-background bg-primary" />
                    <p className="text-sm font-medium">{event.title || humanize(event.event_type)}</p>
                    {event.body && (
                      <p className="mt-0.5 whitespace-pre-wrap text-sm text-muted-foreground">
                        {event.body}
                      </p>
                    )}
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {formatDateTime(event.occurred_at)}
                    </p>
                  </li>
                ))}
              </ol>

              <div className="mt-4 space-y-2 border-t pt-4">
                <Textarea
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="Add a note — recruiter reply, interview feedback, next steps…"
                />
                <Button
                  size="sm"
                  disabled={!note.trim()}
                  loading={addNote.isPending}
                  onClick={() => addNote.mutate()}
                >
                  <MessageSquarePlus className="h-3.5 w-3.5" /> Add note
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Interviews</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {data.interviews.length === 0 && (
                <p className="text-sm text-muted-foreground">No interviews scheduled.</p>
              )}
              {data.interviews.map((interview) => (
                <div key={interview.id} className="rounded-md border p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="secondary">{humanize(interview.interview_type)}</Badge>
                    <Badge variant="muted">Round {interview.round_number}</Badge>
                    <Badge
                      variant={
                        interview.result === 'PASSED'
                          ? 'success'
                          : interview.result === 'FAILED'
                            ? 'destructive'
                            : 'muted'
                      }
                    >
                      {humanize(interview.result)}
                    </Badge>
                    <span className="ml-auto text-xs text-muted-foreground">
                      {interview.scheduled_at ? formatDateTime(interview.scheduled_at) : 'Not scheduled'}
                    </span>
                  </div>
                  {interview.preparation_notes && (
                    <p className="mt-2 whitespace-pre-wrap text-sm text-muted-foreground">
                      {interview.preparation_notes}
                    </p>
                  )}
                  <Link
                    href="/interviews"
                    className="mt-2 inline-block text-xs text-primary hover:underline"
                  >
                    Manage in Interviews →
                  </Link>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Status</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <Badge className={STATUS_STYLES[data.status]}>{humanize(data.status)}</Badge>

              <Select
                value={data.status}
                onChange={(event) => updateStatus.mutate(event.target.value as ApplicationStatus)}
              >
                {STATUS_OPTIONS.map((status) => (
                  <option key={status} value={status}>
                    {humanize(status)}
                  </option>
                ))}
              </Select>

              {data.status !== 'APPLIED' && !data.applied_at && (
                <Button variant="success" className="w-full" onClick={() => setApplyOpen(true)}>
                  <CheckCircle2 className="h-4 w-4" /> I applied to this
                </Button>
              )}

              <dl className="space-y-2 border-t pt-3 text-sm">
                <Row label="Applied" value={data.applied_at ? formatDateTime(data.applied_at) : '—'} />
                <Row
                  label="First response"
                  value={data.first_response_at ? formatDateTime(data.first_response_at) : 'Awaiting'}
                />
                <Row
                  label="Match at apply"
                  value={data.match_score_at_apply?.toFixed(0) ?? '—'}
                />
                <Row label="Source" value={data.source || '—'} />
                {data.next_action && <Row label="Next action" value={data.next_action} />}
                {data.next_action_date && (
                  <Row label="Due" value={relativeTime(data.next_action_date)} />
                )}
              </dl>

              {data.application_url && (
                <a href={data.application_url} target="_blank" rel="noopener noreferrer">
                  <Button variant="outline" className="w-full">
                    Open posting <ExternalLink className="h-3.5 w-3.5" />
                  </Button>
                </a>
              )}

              {job && (
                <Link href={`/jobs/${job.id}`}>
                  <Button variant="ghost" className="w-full">
                    View job details
                  </Button>
                </Link>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Resume used</CardTitle>
            </CardHeader>
            <CardContent>
              {data.resume_version_id ? (
                <Link href={`/resumes/${data.resume_version_id}`}>
                  <Button variant="outline" className="w-full">
                    <FileText className="h-4 w-4" /> View tailored resume
                  </Button>
                </Link>
              ) : (
                <div className="space-y-2">
                  <p className="text-sm text-muted-foreground">
                    No tailored resume attached to this application.
                  </p>
                  {job && (
                    <Link href={`/jobs/${job.id}?tailor=1`}>
                      <Button variant="outline" size="sm" className="w-full">
                        <FileText className="h-3.5 w-3.5" /> Tailor one now
                      </Button>
                    </Link>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={applyOpen}
        onOpenChange={setApplyOpen}
        title="Confirm you applied"
        description="This records that you submitted the application yourself. JobPilot never submits applications on your behalf."
        confirmLabel="Yes, I applied"
        loading={markApplied.isPending}
        onConfirm={() => markApplied.mutate()}
      />

      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title="Remove this application?"
        description="The tracking record, its timeline and interviews will be deleted. The job itself stays in your list."
        confirmLabel="Delete"
        destructive
        loading={remove.isPending}
        onConfirm={() => remove.mutate()}
      />

      <Dialog open={interviewOpen} onOpenChange={setInterviewOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Schedule an interview</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="itype">Type</Label>
              <Select
                id="itype"
                value={interviewForm.interview_type}
                onChange={(event) =>
                  setInterviewForm((form) => ({
                    ...form,
                    interview_type: event.target.value as InterviewType,
                  }))
                }
              >
                {INTERVIEW_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {humanize(type)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ischeduled">Date &amp; time</Label>
              <Input
                id="ischeduled"
                type="datetime-local"
                value={interviewForm.scheduled_at}
                onChange={(event) =>
                  setInterviewForm((form) => ({ ...form, scheduled_at: event.target.value }))
                }
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="imode">Mode</Label>
                <Input
                  id="imode"
                  placeholder="Video / On-site"
                  value={interviewForm.mode}
                  onChange={(event) =>
                    setInterviewForm((form) => ({ ...form, mode: event.target.value }))
                  }
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="iinterviewer">Interviewer</Label>
                <Input
                  id="iinterviewer"
                  value={interviewForm.interviewer}
                  onChange={(event) =>
                    setInterviewForm((form) => ({ ...form, interviewer: event.target.value }))
                  }
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="iprep">Preparation notes</Label>
              <Textarea
                id="iprep"
                value={interviewForm.preparation_notes}
                onChange={(event) =>
                  setInterviewForm((form) => ({ ...form, preparation_notes: event.target.value }))
                }
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setInterviewOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => createInterview.mutate()} loading={createInterview.isPending}>
              Schedule
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={reminderOpen} onOpenChange={setReminderOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Set a reminder</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="rtitle">Title</Label>
              <Input
                id="rtitle"
                placeholder="Follow up with the recruiter"
                value={reminderForm.title}
                onChange={(event) =>
                  setReminderForm((form) => ({ ...form, title: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="rdue">Due</Label>
              <Input
                id="rdue"
                type="datetime-local"
                value={reminderForm.due_at}
                onChange={(event) =>
                  setReminderForm((form) => ({ ...form, due_at: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="rnotes">Notes</Label>
              <Textarea
                id="rnotes"
                value={reminderForm.notes}
                onChange={(event) =>
                  setReminderForm((form) => ({ ...form, notes: event.target.value }))
                }
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setReminderOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => createReminder.mutate()}
              loading={createReminder.isPending}
              disabled={!reminderForm.title || !reminderForm.due_at}
            >
              Set reminder
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  )
}
