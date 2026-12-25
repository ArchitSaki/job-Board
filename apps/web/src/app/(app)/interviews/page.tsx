'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarPlus, MessagesSquare, Trash2 } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import {
  Badge,
  Button,
  Card,
  CardContent,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorState,
  Input,
  Label,
  Select,
  Skeleton,
  Textarea,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { InterviewResult, InterviewType } from '@/lib/types'
import { formatDateTime, humanize } from '@/lib/utils'

const INTERVIEW_TYPES: InterviewType[] = [
  'HR',
  'TECHNICAL',
  'DSA',
  'SYSTEM_DESIGN',
  'AI_ML',
  'MANAGERIAL',
  'FINAL',
]

const RESULTS: InterviewResult[] = ['PENDING', 'PASSED', 'FAILED', 'CANCELLED', 'NO_SHOW']

export default function InterviewsPage() {
  const queryClient = useQueryClient()
  const [open, setOpen] = React.useState(false)
  const [form, setForm] = React.useState({
    company: '',
    role: '',
    interview_type: 'TECHNICAL' as InterviewType,
    scheduled_at: '',
    mode: '',
    interviewer: '',
    preparation_notes: '',
  })

  const interviews = useQuery({ queryKey: ['interviews'], queryFn: () => api.interviews.list() })
  const stats = useQuery({ queryKey: ['interview-stats'], queryFn: api.analytics.interviews })

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['interviews'] })
    void queryClient.invalidateQueries({ queryKey: ['interview-stats'] })
  }

  const create = useMutation({
    mutationFn: () =>
      api.interviews.create({
        ...form,
        scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null,
      }),
    onSuccess: () => {
      setOpen(false)
      toast.success('Interview added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const update = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      api.interviews.update(id, patch),
    onSuccess: () => {
      toast.success('Updated')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: api.interviews.remove,
    onSuccess: () => {
      toast.success('Interview removed')
      invalidate()
    },
  })

  const now = Date.now()
  const upcoming =
    interviews.data?.filter(
      (item) => item.scheduled_at && new Date(item.scheduled_at).getTime() >= now,
    ) ?? []
  const past =
    interviews.data?.filter(
      (item) => !item.scheduled_at || new Date(item.scheduled_at).getTime() < now,
    ) ?? []

  return (
    <>
      <PageHeader
        title="Interviews"
        description="Track rounds, interviewers, questions asked and your preparation notes."
        actions={
          <Button onClick={() => setOpen(true)}>
            <CalendarPlus className="h-4 w-4" /> Add interview
          </Button>
        }
      />

      <div className="mb-6 grid grid-cols-3 gap-3">
        {[
          ['Total', stats.data?.total ?? 0],
          ['Upcoming', stats.data?.upcoming ?? 0],
          ['Passed', stats.data?.passed ?? 0],
        ].map(([label, value]) => (
          <Card key={String(label)} className="p-4">
            <p className="text-xs uppercase tracking-wide text-muted-foreground">{label}</p>
            <p className="mt-1 text-2xl font-semibold">{value}</p>
          </Card>
        ))}
      </div>

      {interviews.isError && (
        <ErrorState
          message={(interviews.error as Error).message}
          onRetry={() => void interviews.refetch()}
        />
      )}

      {interviews.isLoading && (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, index) => (
            <Skeleton key={index} className="h-28" />
          ))}
        </div>
      )}

      {interviews.data?.length === 0 && (
        <EmptyState
          icon={MessagesSquare}
          title="No interviews yet"
          description="Add an interview here, or move an application to an interview stage and one is created for you."
          action={<Button onClick={() => setOpen(true)}>Add your first interview</Button>}
        />
      )}

      {upcoming.length > 0 && (
        <>
          <h2 className="mb-3 text-lg font-semibold">Upcoming</h2>
          <div className="mb-6 space-y-3">
            {upcoming.map((interview) => (
              <InterviewCard
                key={interview.id}
                interview={interview}
                onUpdate={(patch) => update.mutate({ id: interview.id, patch })}
                onRemove={() => remove.mutate(interview.id)}
              />
            ))}
          </div>
        </>
      )}

      {past.length > 0 && (
        <>
          <h2 className="mb-3 text-lg font-semibold">Past &amp; unscheduled</h2>
          <div className="space-y-3">
            {past.map((interview) => (
              <InterviewCard
                key={interview.id}
                interview={interview}
                onUpdate={(patch) => update.mutate({ id: interview.id, patch })}
                onRemove={() => remove.mutate(interview.id)}
              />
            ))}
          </div>
        </>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>Add an interview</DialogTitle>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="company">Company</Label>
              <Input
                id="company"
                value={form.company}
                onChange={(event) => setForm((f) => ({ ...f, company: event.target.value }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="role">Role</Label>
              <Input
                id="role"
                value={form.role}
                onChange={(event) => setForm((f) => ({ ...f, role: event.target.value }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="type">Type</Label>
              <Select
                id="type"
                value={form.interview_type}
                onChange={(event) =>
                  setForm((f) => ({ ...f, interview_type: event.target.value as InterviewType }))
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
              <Label htmlFor="when">Date &amp; time</Label>
              <Input
                id="when"
                type="datetime-local"
                value={form.scheduled_at}
                onChange={(event) => setForm((f) => ({ ...f, scheduled_at: event.target.value }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="mode">Mode</Label>
              <Input
                id="mode"
                placeholder="Video / On-site"
                value={form.mode}
                onChange={(event) => setForm((f) => ({ ...f, mode: event.target.value }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="interviewer">Interviewer</Label>
              <Input
                id="interviewer"
                value={form.interviewer}
                onChange={(event) => setForm((f) => ({ ...f, interviewer: event.target.value }))}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="prep">Preparation notes</Label>
            <Textarea
              id="prep"
              rows={3}
              value={form.preparation_notes}
              onChange={(event) =>
                setForm((f) => ({ ...f, preparation_notes: event.target.value }))
              }
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => create.mutate()} loading={create.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function InterviewCard({
  interview,
  onUpdate,
  onRemove,
}: {
  interview: import('@/lib/types').Interview
  onUpdate: (patch: Record<string, unknown>) => void
  onRemove: () => void
}) {
  const [feedback, setFeedback] = React.useState(interview.feedback)
  const [expanded, setExpanded] = React.useState(false)

  return (
    <Card>
      <CardContent className="pt-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="font-medium">
              {interview.role || 'Interview'}
              {interview.company && ` — ${interview.company}`}
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              <Badge variant="secondary">{humanize(interview.interview_type)}</Badge>
              <Badge variant="muted">Round {interview.round_number}</Badge>
              {interview.mode && <Badge variant="muted">{interview.mode}</Badge>}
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
            </div>
            <p className="mt-1.5 text-xs text-muted-foreground">
              {interview.scheduled_at ? formatDateTime(interview.scheduled_at) : 'Not scheduled'}
              {interview.interviewer && ` · with ${interview.interviewer}`}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <Select
              className="h-8 w-32"
              value={interview.result}
              onChange={(event) => onUpdate({ result: event.target.value })}
            >
              {RESULTS.map((result) => (
                <option key={result} value={result}>
                  {humanize(result)}
                </option>
              ))}
            </Select>
            <Button variant="ghost" size="icon" onClick={onRemove} aria-label="Delete interview">
              <Trash2 className="h-4 w-4" />
            </Button>
          </div>
        </div>

        {interview.preparation_notes && (
          <p className="mt-3 whitespace-pre-wrap rounded-md bg-muted/50 p-3 text-sm">
            {interview.preparation_notes}
          </p>
        )}

        <button
          className="mt-3 text-xs text-primary hover:underline"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? 'Hide feedback' : 'Add / edit feedback'}
        </button>

        {expanded && (
          <div className="mt-2 space-y-2">
            <Textarea
              rows={3}
              value={feedback}
              onChange={(event) => setFeedback(event.target.value)}
              placeholder="What was asked? What went well? What to revise?"
            />
            <Button size="sm" onClick={() => onUpdate({ feedback })}>
              Save feedback
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
