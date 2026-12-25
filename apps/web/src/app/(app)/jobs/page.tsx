'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Filter, RefreshCw, Save, Search, Sparkles, X } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import { JobCard, JobCardSkeleton } from '@/components/jobs/job-card'
import {
  Badge,
  Button,
  Card,
  CardContent,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorState,
  Input,
  Label,
  Select,
} from '@/components/ui'
import { api } from '@/lib/api'
import type {
  EmploymentType,
  JobSearchFilters,
  JobSummary,
  Page,
  ParsedQuery,
  RemoteType,
} from '@/lib/types'

const SORT_OPTIONS = [
  { value: 'rank', label: 'Best match first' },
  { value: 'date', label: 'Newest first' },
  { value: 'match', label: 'Match score' },
  { value: 'salary', label: 'Highest pay' },
]

const DEFAULT_FILTERS: JobSearchFilters = {
  page: 1,
  page_size: 20,
  sort_by: 'rank',
  sort_dir: 'desc',
}

export default function JobsPage() {
  const queryClient = useQueryClient()

  const [naturalQuery, setNaturalQuery] = React.useState('')
  const [filters, setFilters] = React.useState<JobSearchFilters>(DEFAULT_FILTERS)
  const [parsed, setParsed] = React.useState<ParsedQuery | null>(null)
  const [showFilters, setShowFilters] = React.useState(false)
  const [saveDialogOpen, setSaveDialogOpen] = React.useState(false)
  const [saveName, setSaveName] = React.useState('')

  const sources = useQuery({ queryKey: ['job-sources'], queryFn: api.jobs.sources })

  const results = useQuery<Page<JobSummary>>({
    queryKey: ['jobs', filters],
    queryFn: () => api.jobs.search(filters),
  })

  const naturalSearch = useMutation({
    mutationFn: (query: string) => api.jobs.naturalSearch({ query, page: 1, page_size: 20 }),
    onSuccess: (response) => {
      setParsed(response.parsed)
      setFilters({ ...response.parsed.filters, page: 1, page_size: 20 })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const discover = useMutation({
    mutationFn: () =>
      api.jobs.discover({
        queries: parsed?.filters.roles?.length ? parsed.filters.roles : undefined,
        locations: parsed?.filters.locations?.length ? parsed.filters.locations : undefined,
      }),
    onSuccess: (result) => {
      toast.success(result.message)
      setTimeout(() => void queryClient.invalidateQueries({ queryKey: ['jobs'] }), 4000)
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const saveSearch = useMutation({
    mutationFn: () =>
      api.jobs.savedSearches.create({
        name: saveName || 'Untitled search',
        query_text: naturalQuery,
        filters,
      }),
    onSuccess: () => {
      toast.success('Search saved')
      setSaveDialogOpen(false)
      setSaveName('')
      void queryClient.invalidateQueries({ queryKey: ['saved-searches'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const update = (patch: Partial<JobSearchFilters>) =>
    setFilters((current) => ({ ...current, ...patch, page: patch.page ?? 1 }))

  const clearAll = () => {
    setFilters(DEFAULT_FILTERS)
    setParsed(null)
    setNaturalQuery('')
  }

  const activeFilterCount = React.useMemo(() => {
    let count = 0
    if (filters.roles?.length) count += 1
    if (filters.skills?.length) count += 1
    if (filters.locations?.length) count += 1
    if (filters.remote_types?.length) count += 1
    if (filters.employment_types?.length) count += 1
    if (filters.min_salary) count += 1
    if (filters.max_experience_years !== null && filters.max_experience_years !== undefined) count += 1
    if (filters.graduation_year) count += 1
    if (filters.posted_within_days) count += 1
    if (filters.min_match_score) count += 1
    if (filters.sources?.length) count += 1
    return count
  }, [filters])

  const totalPages = results.data ? Math.max(1, Math.ceil(results.data.total / (filters.page_size ?? 20))) : 1

  return (
    <>
      <PageHeader
        title="Discover jobs"
        description="Search in plain English, or filter precisely. Every job is scored against your profile."
        actions={
          <>
            <Button variant="outline" onClick={() => setSaveDialogOpen(true)}>
              <Save className="h-4 w-4" /> Save search
            </Button>
            <Button onClick={() => discover.mutate()} loading={discover.isPending}>
              <RefreshCw className="h-4 w-4" /> Fetch new jobs
            </Button>
          </>
        }
      />

      <Card className="mb-4">
        <CardContent className="pt-5">
          <form
            onSubmit={(event) => {
              event.preventDefault()
              if (naturalQuery.trim()) naturalSearch.mutate(naturalQuery.trim())
            }}
            className="flex flex-col gap-2 sm:flex-row"
          >
            <div className="relative flex-1">
              <Sparkles className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={naturalQuery}
                onChange={(event) => setNaturalQuery(event.target.value)}
                placeholder="e.g. AI/ML fresher jobs in Pune and Bangalore paying at least 8 LPA"
                className="pl-9"
              />
            </div>
            <Button type="submit" loading={naturalSearch.isPending}>
              <Search className="h-4 w-4" /> Search
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => setShowFilters((value) => !value)}
            >
              <Filter className="h-4 w-4" /> Filters
              {activeFilterCount > 0 && <Badge variant="default">{activeFilterCount}</Badge>}
            </Button>
          </form>

          {parsed && (
            <div className="mt-3 rounded-md border bg-muted/40 p-3 text-sm">
              <p className="text-muted-foreground">
                <span className="font-medium text-foreground">Understood as: </span>
                {parsed.interpretation}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Parsed by {parsed.parser}
                {parsed.unparsed_terms.length > 0 &&
                  ` · ignored: ${parsed.unparsed_terms.slice(0, 6).join(', ')}`}
              </p>
            </div>
          )}

          {showFilters && (
            <div className="mt-4 grid gap-3 border-t pt-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-1.5">
                <Label htmlFor="location">Location</Label>
                <Input
                  id="location"
                  placeholder="Pune"
                  defaultValue={filters.locations?.[0] ?? ''}
                  onBlur={(event) =>
                    update({ locations: event.target.value ? [event.target.value] : [] })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="skill">Skill</Label>
                <Input
                  id="skill"
                  placeholder="Python"
                  defaultValue={filters.skills?.[0] ?? ''}
                  onBlur={(event) =>
                    update({ skills: event.target.value ? [event.target.value] : [] })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="remote">Work mode</Label>
                <Select
                  id="remote"
                  value={filters.remote_types?.[0] ?? ''}
                  onChange={(event) =>
                    update({
                      remote_types: event.target.value
                        ? [event.target.value as RemoteType]
                        : [],
                    })
                  }
                >
                  <option value="">Any</option>
                  <option value="REMOTE">Remote</option>
                  <option value="HYBRID">Hybrid</option>
                  <option value="ONSITE">On-site</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="employment">Job type</Label>
                <Select
                  id="employment"
                  value={filters.employment_types?.[0] ?? ''}
                  onChange={(event) =>
                    update({
                      employment_types: event.target.value
                        ? [event.target.value as EmploymentType]
                        : [],
                    })
                  }
                >
                  <option value="">Any</option>
                  <option value="FULL_TIME">Full time</option>
                  <option value="INTERNSHIP">Internship</option>
                  <option value="CONTRACT">Contract</option>
                  <option value="PART_TIME">Part time</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="min-salary">Minimum pay (LPA)</Label>
                <Input
                  id="min-salary"
                  type="number"
                  min={0}
                  placeholder="8"
                  defaultValue={filters.min_salary ? filters.min_salary / 100_000 : ''}
                  onBlur={(event) =>
                    update({
                      min_salary: event.target.value ? Number(event.target.value) * 100_000 : null,
                    })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="max-exp">Max experience (years)</Label>
                <Input
                  id="max-exp"
                  type="number"
                  min={0}
                  placeholder="2"
                  defaultValue={filters.max_experience_years ?? ''}
                  onBlur={(event) =>
                    update({
                      max_experience_years: event.target.value ? Number(event.target.value) : null,
                    })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="grad-year">Graduation year</Label>
                <Input
                  id="grad-year"
                  type="number"
                  placeholder="2027"
                  defaultValue={filters.graduation_year ?? ''}
                  onBlur={(event) =>
                    update({ graduation_year: event.target.value ? Number(event.target.value) : null })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="min-score">Minimum match score</Label>
                <Input
                  id="min-score"
                  type="number"
                  min={0}
                  max={100}
                  placeholder="70"
                  defaultValue={filters.min_match_score ?? ''}
                  onBlur={(event) =>
                    update({ min_match_score: event.target.value ? Number(event.target.value) : null })
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="posted">Posted within</Label>
                <Select
                  id="posted"
                  value={filters.posted_within_days ?? ''}
                  onChange={(event) =>
                    update({
                      posted_within_days: event.target.value ? Number(event.target.value) : null,
                    })
                  }
                >
                  <option value="">Any time</option>
                  <option value="1">Last 24 hours</option>
                  <option value="7">Last 7 days</option>
                  <option value="30">Last 30 days</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="source">Source</Label>
                <Select
                  id="source"
                  value={filters.sources?.[0] ?? ''}
                  onChange={(event) =>
                    update({ sources: event.target.value ? [event.target.value] : [] })
                  }
                >
                  <option value="">All sources</option>
                  {sources.data?.map((source) => (
                    <option key={source.slug} value={source.slug}>
                      {source.name}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sort">Sort by</Label>
                <Select
                  id="sort"
                  value={filters.sort_by}
                  onChange={(event) => update({ sort_by: event.target.value })}
                >
                  {SORT_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="flex items-end">
                <Button variant="ghost" onClick={clearAll} className="w-full">
                  <X className="h-4 w-4" /> Clear all
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <div className="mb-3 flex items-center justify-between text-sm text-muted-foreground">
        <span>
          {results.isLoading
            ? 'Searching…'
            : `${results.data?.total.toLocaleString('en-IN') ?? 0} job${
                results.data?.total === 1 ? '' : 's'
              }`}
        </span>
        <Select
          value={filters.sort_by}
          onChange={(event) => update({ sort_by: event.target.value })}
          className="h-8 w-auto"
        >
          {SORT_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </Select>
      </div>

      {results.isError && (
        <ErrorState
          message={(results.error as Error).message}
          onRetry={() => void results.refetch()}
        />
      )}

      <div className="space-y-3">
        {results.isLoading &&
          Array.from({ length: 5 }).map((_, index) => <JobCardSkeleton key={index} />)}

        {results.data?.items.length === 0 && (
          <EmptyState
            icon={Search}
            title="No jobs match these filters"
            description="Try widening your filters, or fetch fresh postings from your enabled sources."
            action={
              <div className="flex gap-2">
                <Button variant="outline" onClick={clearAll}>
                  Clear filters
                </Button>
                <Button onClick={() => discover.mutate()} loading={discover.isPending}>
                  <RefreshCw className="h-4 w-4" /> Fetch new jobs
                </Button>
              </div>
            }
          />
        )}

        {results.data?.items.map((job) => <JobCard key={job.id} job={job} />)}
      </div>

      {results.data && results.data.total > (filters.page_size ?? 20) && (
        <div className="mt-6 flex items-center justify-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={(filters.page ?? 1) <= 1}
            onClick={() => setFilters((f) => ({ ...f, page: (f.page ?? 1) - 1 }))}
          >
            Previous
          </Button>
          <span className="px-2 text-sm text-muted-foreground">
            Page {filters.page ?? 1} of {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={(filters.page ?? 1) >= totalPages}
            onClick={() => setFilters((f) => ({ ...f, page: (f.page ?? 1) + 1 }))}
          >
            Next
          </Button>
        </div>
      )}

      <Dialog open={saveDialogOpen} onOpenChange={setSaveDialogOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Save this search</DialogTitle>
            <DialogDescription>
              Saved searches keep your filters so you can re-run them in one click.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="search-name">Name</Label>
            <Input
              id="search-name"
              value={saveName}
              onChange={(event) => setSaveName(event.target.value)}
              placeholder="AI/ML fresher roles in Pune"
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setSaveDialogOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => saveSearch.mutate()} loading={saveSearch.isPending}>
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
