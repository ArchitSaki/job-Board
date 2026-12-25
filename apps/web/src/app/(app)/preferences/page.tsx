'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/layout/app-shell'
import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  ErrorState,
  Input,
  Label,
  Select,
  Skeleton,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { EmploymentType, Preference, RemoteType } from '@/lib/types'
import { humanize, splitList } from '@/lib/utils'

const DEFAULT_WEIGHTS: Record<string, number> = {
  skills: 0.35,
  experience: 0.2,
  role: 0.15,
  education: 0.1,
  location: 0.05,
  salary: 0.1,
  preference: 0.05,
}

const WEIGHT_LABELS: Record<string, string> = {
  skills: 'Technical skills',
  experience: 'Experience fit',
  role: 'Role alignment',
  education: 'Education eligibility',
  location: 'Location',
  salary: 'Salary',
  preference: 'Career preference',
}

const EMPLOYMENT_TYPES: EmploymentType[] = ['FULL_TIME', 'INTERNSHIP', 'CONTRACT', 'PART_TIME']

export default function PreferencesPage() {
  const queryClient = useQueryClient()
  const preferences = useQuery({ queryKey: ['preferences'], queryFn: api.profile.preferences.get })

  const [form, setForm] = React.useState<Partial<Preference>>({})
  const [rolesText, setRolesText] = React.useState('')
  const [locationsText, setLocationsText] = React.useState('')
  const [excludedText, setExcludedText] = React.useState('')
  const [weights, setWeights] = React.useState<Record<string, number>>(DEFAULT_WEIGHTS)

  React.useEffect(() => {
    if (!preferences.data) return
    setForm(preferences.data)
    setRolesText(preferences.data.target_roles.join(', '))
    setLocationsText(preferences.data.locations.join(', '))
    setExcludedText(preferences.data.excluded_companies.join(', '))
    setWeights({ ...DEFAULT_WEIGHTS, ...preferences.data.match_weights })
  }, [preferences.data])

  const save = useMutation({
    mutationFn: () => {
      const gradYear = form.graduation_year ? Number(form.graduation_year) : null
      const normalizedGradYear =
        gradYear && gradYear > 0 && gradYear < 100 ? 2000 + gradYear : gradYear

      const payload: Partial<Preference> = {
        target_roles: splitList(rolesText),
        locations: splitList(locationsText),
        remote_preference: form.remote_preference ?? 'UNKNOWN',
        min_salary: form.min_salary ? Math.round(Number(form.min_salary)) : null,
        salary_currency: form.salary_currency || 'INR',
        max_experience_years:
          form.max_experience_years !== undefined &&
          form.max_experience_years !== null &&
          !Number.isNaN(Number(form.max_experience_years))
            ? Number(form.max_experience_years)
            : 2.0,
        employment_types: form.employment_types ?? [],
        company_sizes: form.company_sizes ?? [],
        industries: form.industries ?? [],
        excluded_companies: splitList(excludedText),
        graduation_year: normalizedGradYear,
        match_weights: weights,
        disabled_sources: form.disabled_sources ?? [],
      }

      return api.profile.preferences.update(payload)
    },
    onSuccess: () => {
      toast.success('Preferences saved', {
        description: 'Your existing job matches are being re-scored in the background.',
      })
      void queryClient.invalidateQueries({ queryKey: ['preferences'] })
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const weightTotal = Object.values(weights).reduce((total, value) => total + value, 0)

  if (preferences.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-1/3" />
        <Skeleton className="h-96" />
      </div>
    )
  }

  if (preferences.isError) {
    return (
      <ErrorState
        message={(preferences.error as Error).message}
        onRetry={() => void preferences.refetch()}
      />
    )
  }

  return (
    <>
      <PageHeader
        title="Job preferences"
        description="These drive which jobs are discovered, how they're filtered, and how they're scored."
        actions={
          <Button onClick={() => save.mutate()} loading={save.isPending}>
            Save preferences
          </Button>
        }
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">What you&apos;re looking for</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="roles">Target roles</Label>
              <Input
                id="roles"
                value={rolesText}
                onChange={(event) => setRolesText(event.target.value)}
                placeholder="AI Engineer, ML Engineer, Backend Engineer"
              />
              <p className="text-xs text-muted-foreground">
                Comma separated. Also used as discovery search terms.
              </p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="locations">Preferred locations</Label>
              <Input
                id="locations"
                value={locationsText}
                onChange={(event) => setLocationsText(event.target.value)}
                placeholder="Pune, Bangalore, Hyderabad, Remote"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="remote">Remote preference</Label>
                <Select
                  id="remote"
                  value={form.remote_preference ?? 'UNKNOWN'}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      remote_preference: event.target.value as RemoteType,
                    }))
                  }
                >
                  <option value="UNKNOWN">No preference</option>
                  <option value="REMOTE">Remote</option>
                  <option value="HYBRID">Hybrid</option>
                  <option value="ONSITE">On-site</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="grad">Graduation year</Label>
                <Input
                  id="grad"
                  type="number"
                  value={form.graduation_year ?? ''}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      graduation_year: event.target.value ? Number(event.target.value) : null,
                    }))
                  }
                  placeholder="2027"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="salary">Minimum salary (LPA)</Label>
                <Input
                  id="salary"
                  type="number"
                  value={form.min_salary ? form.min_salary / 100_000 : ''}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      min_salary: event.target.value ? Number(event.target.value) * 100_000 : null,
                    }))
                  }
                  placeholder="8"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="max-exp">Max experience demanded (years)</Label>
                <Input
                  id="max-exp"
                  type="number"
                  step="0.5"
                  value={form.max_experience_years ?? 2}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      max_experience_years: Number(event.target.value),
                    }))
                  }
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label>Employment types</Label>
              <div className="flex flex-wrap gap-2">
                {EMPLOYMENT_TYPES.map((type) => {
                  const selected = form.employment_types?.includes(type)
                  return (
                    <button
                      key={type}
                      type="button"
                      onClick={() =>
                        setForm((current) => {
                          const existing = current.employment_types ?? []
                          return {
                            ...current,
                            employment_types: selected
                              ? existing.filter((value) => value !== type)
                              : [...existing, type],
                          }
                        })
                      }
                      className={`rounded-full border px-3 py-1 text-sm transition-colors ${
                        selected
                          ? 'border-primary bg-primary/10 text-primary'
                          : 'text-muted-foreground hover:bg-accent'
                      }`}
                    >
                      {humanize(type)}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="excluded">Companies to exclude</Label>
              <Input
                id="excluded"
                value={excludedText}
                onChange={(event) => setExcludedText(event.target.value)}
                placeholder="Companies you never want to see"
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-start justify-between space-y-0 pb-3">
            <div>
              <CardTitle className="text-base">Match score weights</CardTitle>
              <p className="mt-1 text-xs text-muted-foreground">
                Control what a “good match” means to you. Weights are normalised, so they need not
                sum to 1.
              </p>
            </div>
            <Button variant="ghost" size="sm" onClick={() => setWeights(DEFAULT_WEIGHTS)}>
              <RotateCcw className="h-3.5 w-3.5" /> Reset
            </Button>
          </CardHeader>
          <CardContent className="space-y-4">
            {Object.entries(weights).map(([key, value]) => (
              <div key={key} className="space-y-1.5">
                <div className="flex items-center justify-between text-sm">
                  <Label htmlFor={`w-${key}`}>{WEIGHT_LABELS[key] ?? humanize(key)}</Label>
                  <span className="tabular-nums text-muted-foreground">
                    {((value / weightTotal) * 100).toFixed(0)}%
                  </span>
                </div>
                <input
                  id={`w-${key}`}
                  type="range"
                  min={0}
                  max={0.6}
                  step={0.01}
                  value={value}
                  onChange={(event) =>
                    setWeights((current) => ({ ...current, [key]: Number(event.target.value) }))
                  }
                  className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-muted accent-primary"
                />
              </div>
            ))}

            <p className="border-t pt-3 text-xs text-muted-foreground">
              Changing weights re-scores your existing matches in the background.
            </p>
          </CardContent>
        </Card>
      </div>

      <div className="mt-6">
        <Button onClick={() => save.mutate()} loading={save.isPending}>
          Save preferences
        </Button>
      </div>
    </>
  )
}
