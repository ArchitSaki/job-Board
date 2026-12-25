'use client'

import {
  DndContext,
  DragOverlay,
  PointerSensor,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from '@dnd-kit/core'
import { useDraggable } from '@dnd-kit/core'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Briefcase, ExternalLink, GripVertical, LayoutGrid, List } from 'lucide-react'
import Link from 'next/link'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  ScoreDonut,
  Skeleton,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { Application, ApplicationStatus, KanbanColumn } from '@/lib/types'
import { STATUS_STYLES, cn, formatSalary, humanize, relativeTime } from '@/lib/utils'

function ApplicationCard({
  application,
  dragging,
}: {
  application: Application
  dragging?: boolean
}) {
  const job = application.job

  return (
    <Card
      className={cn(
        'group p-3 transition-shadow',
        dragging ? 'rotate-1 shadow-lg' : 'hover:shadow-md',
      )}
    >
      <div className="flex items-start gap-2">
        <GripVertical className="mt-0.5 h-4 w-4 shrink-0 cursor-grab text-muted-foreground/40 group-hover:text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <Link
            href={`/applications/${application.id}`}
            className="line-clamp-2 text-sm font-medium leading-snug hover:text-primary hover:underline"
          >
            {job?.title ?? 'Untitled role'}
          </Link>
          <p className="mt-0.5 truncate text-xs text-muted-foreground">{job?.company}</p>

          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {job?.location && (
              <Badge variant="muted" className="max-w-[130px] truncate">
                {job.location}
              </Badge>
            )}
            {(job?.salary_min || job?.salary_max) && (
              <Badge variant="muted">
                {formatSalary(job.salary_min, job.salary_max, job.salary_currency || 'INR')}
              </Badge>
            )}
          </div>

          <div className="mt-2 flex items-center justify-between">
            <span className="text-[11px] text-muted-foreground">
              {application.applied_at
                ? `Applied ${relativeTime(application.applied_at)}`
                : relativeTime(application.updated_at)}
            </span>
            {application.match_score_at_apply != null && (
              <span className="text-[11px] font-medium tabular-nums text-muted-foreground">
                {application.match_score_at_apply.toFixed(0)} match
              </span>
            )}
          </div>
        </div>
      </div>
    </Card>
  )
}

function DraggableCard({ application }: { application: Application }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: application.id,
    data: { status: application.status },
  })

  return (
    <div
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      className={cn('touch-none', isDragging && 'opacity-40')}
    >
      <ApplicationCard application={application} />
    </div>
  )
}

function Lane({ column }: { column: KanbanColumn }) {
  const { setNodeRef, isOver } = useDroppable({ id: column.status })

  return (
    <div
      ref={setNodeRef}
      className={cn(
        'flex w-72 shrink-0 flex-col rounded-lg border bg-muted/30 transition-colors',
        isOver && 'border-primary bg-accent/40',
      )}
    >
      <div className="flex items-center justify-between border-b px-3 py-2.5">
        <span className="text-sm font-medium">{column.label}</span>
        <Badge
          variant="muted"
          className={cn('tabular-nums', STATUS_STYLES[column.status])}
        >
          {column.count}
        </Badge>
      </div>

      <div className="flex-1 space-y-2 overflow-y-auto p-2" style={{ maxHeight: 'calc(100vh - 260px)' }}>
        {column.applications.length === 0 && (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">
            Drop a card here
          </p>
        )}
        {column.applications.map((application) => (
          <DraggableCard key={application.id} application={application} />
        ))}
      </div>
    </div>
  )
}

function ListView({ applications }: { applications: Application[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full text-sm">
        <thead className="border-b bg-muted/50 text-left">
          <tr>
            <th className="px-4 py-2.5 font-medium">Role</th>
            <th className="px-4 py-2.5 font-medium">Company</th>
            <th className="px-4 py-2.5 font-medium">Status</th>
            <th className="px-4 py-2.5 font-medium">Match</th>
            <th className="px-4 py-2.5 font-medium">Applied</th>
            <th className="px-4 py-2.5 font-medium">Next action</th>
            <th className="px-4 py-2.5" />
          </tr>
        </thead>
        <tbody>
          {applications.map((application) => (
            <tr key={application.id} className="border-b last:border-0 hover:bg-muted/30">
              <td className="max-w-xs px-4 py-2.5">
                <Link
                  href={`/applications/${application.id}`}
                  className="line-clamp-1 font-medium hover:text-primary hover:underline"
                >
                  {application.job?.title ?? '—'}
                </Link>
              </td>
              <td className="px-4 py-2.5 text-muted-foreground">{application.job?.company}</td>
              <td className="px-4 py-2.5">
                <Badge className={STATUS_STYLES[application.status]}>
                  {humanize(application.status)}
                </Badge>
              </td>
              <td className="px-4 py-2.5 tabular-nums text-muted-foreground">
                {application.match_score_at_apply?.toFixed(0) ?? '—'}
              </td>
              <td className="px-4 py-2.5 text-muted-foreground">
                {relativeTime(application.applied_at)}
              </td>
              <td className="max-w-[200px] px-4 py-2.5 text-muted-foreground">
                <span className="line-clamp-1">{application.next_action || '—'}</span>
              </td>
              <td className="px-4 py-2.5 text-right">
                {application.application_url && (
                  <a
                    href={application.application_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-muted-foreground hover:text-primary"
                  >
                    <ExternalLink className="h-4 w-4" />
                  </a>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function ApplicationsPage() {
  const queryClient = useQueryClient()
  const [view, setView] = React.useState<'board' | 'list'>('board')
  const [activeId, setActiveId] = React.useState<string | null>(null)

  const board = useQuery({ queryKey: ['applications', 'board'], queryFn: api.applications.board })

  const sensors = useSensors(
    // A small activation distance keeps card links clickable.
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
  )

  const move = useMutation({
    mutationFn: ({ id, status }: { id: string; status: ApplicationStatus }) =>
      api.applications.update(id, { status }),
    onMutate: async ({ id, status }) => {
      await queryClient.cancelQueries({ queryKey: ['applications', 'board'] })
      const previous = queryClient.getQueryData(['applications', 'board'])

      // Optimistic move so the card follows the pointer immediately.
      queryClient.setQueryData(['applications', 'board'], (old: typeof board.data) => {
        if (!old) return old
        let moved: Application | undefined
        const strip = (columns: KanbanColumn[]) =>
          columns.map((column) => {
            const remaining = column.applications.filter((application) => {
              if (application.id === id) {
                moved = application
                return false
              }
              return true
            })
            return { ...column, applications: remaining, count: remaining.length }
          })

        const columns = strip(old.columns)
        const terminal = strip(old.terminal)
        if (!moved) return old

        const place = (list: KanbanColumn[]) =>
          list.map((column) =>
            column.status === status
              ? {
                  ...column,
                  applications: [{ ...moved!, status }, ...column.applications],
                  count: column.count + 1,
                }
              : column,
          )

        return { ...old, columns: place(columns), terminal: place(terminal) }
      })

      return { previous }
    },
    onError: (error: Error, _variables, context) => {
      queryClient.setQueryData(['applications', 'board'], context?.previous)
      toast.error(error.message)
    },
    onSuccess: (_data, variables) => {
      toast.success(`Moved to ${humanize(variables.status)}`)
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ['applications'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })

  const handleDragStart = (event: DragStartEvent) => setActiveId(String(event.active.id))

  const handleDragEnd = (event: DragEndEvent) => {
    setActiveId(null)
    const { active, over } = event
    if (!over) return
    const status = over.id as ApplicationStatus
    if (active.data.current?.status === status) return
    move.mutate({ id: String(active.id), status })
  }

  const allApplications = React.useMemo(() => {
    if (!board.data) return []
    return [...board.data.columns, ...board.data.terminal].flatMap((column) => column.applications)
  }, [board.data])

  const activeApplication = allApplications.find((application) => application.id === activeId)

  return (
    <>
      <PageHeader
        title="Applications"
        description="Drag cards between lanes to update status. Rejected and withdrawn are kept separate."
        badge={board.data ? `${board.data.total} tracked` : undefined}
        actions={
          <div className="flex rounded-md border p-0.5">
            <Button
              size="sm"
              variant={view === 'board' ? 'secondary' : 'ghost'}
              onClick={() => setView('board')}
            >
              <LayoutGrid className="h-4 w-4" /> Board
            </Button>
            <Button
              size="sm"
              variant={view === 'list' ? 'secondary' : 'ghost'}
              onClick={() => setView('list')}
            >
              <List className="h-4 w-4" /> List
            </Button>
          </div>
        }
      />

      {board.isError && (
        <ErrorState message={(board.error as Error).message} onRetry={() => void board.refetch()} />
      )}

      {board.isLoading && (
        <div className="flex gap-3 overflow-x-auto">
          {Array.from({ length: 5 }).map((_, index) => (
            <Skeleton key={index} className="h-96 w-72 shrink-0" />
          ))}
        </div>
      )}

      {board.data && board.data.total === 0 && (
        <EmptyState
          icon={Briefcase}
          title="No applications tracked yet"
          description="Track a job from the Discover page and it will appear on this board."
          action={
            <Link href="/jobs">
              <Button>Find jobs</Button>
            </Link>
          }
        />
      )}

      {board.data && board.data.total > 0 && view === 'board' && (
        <DndContext sensors={sensors} onDragStart={handleDragStart} onDragEnd={handleDragEnd}>
          <div className="flex gap-3 overflow-x-auto pb-4">
            {board.data.columns.map((column) => (
              <Lane key={column.status} column={column} />
            ))}
          </div>

          {board.data.terminal.some((column) => column.count > 0) && (
            <>
              <h2 className="mb-2 mt-4 text-sm font-medium text-muted-foreground">Closed</h2>
              <div className="flex gap-3 overflow-x-auto pb-4">
                {board.data.terminal.map((column) => (
                  <Lane key={column.status} column={column} />
                ))}
              </div>
            </>
          )}

          <DragOverlay>
            {activeApplication && <ApplicationCard application={activeApplication} dragging />}
          </DragOverlay>
        </DndContext>
      )}

      {board.data && board.data.total > 0 && view === 'list' && (
        <ListView applications={allApplications} />
      )}
    </>
  )
}
