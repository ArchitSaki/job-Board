'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  CheckCircle2,
  CircleAlert,
  Cpu,
  Database,
  KeyRound,
  RefreshCw,
  XCircle,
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
  Input,
  Label,
  Skeleton,
  Switch,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui'
import { api } from '@/lib/api'
import { formatDateTime, humanize, relativeTime } from '@/lib/utils'

export default function SettingsPage() {
  const queryClient = useQueryClient()

  const status = useQuery({ queryKey: ['system-status'], queryFn: api.system.status })
  const config = useQuery({ queryKey: ['system-config'], queryFn: api.system.config })
  const sources = useQuery({ queryKey: ['job-sources'], queryFn: api.jobs.sources })
  const usage = useQuery({ queryKey: ['ai-usage'], queryFn: () => api.observability.aiUsage(30) })
  const runs = useQuery({
    queryKey: ['agent-runs'],
    queryFn: () => api.observability.agentRuns({ limit: 25 }),
  })
  const ingestion = useQuery({ queryKey: ['ingestion-runs'], queryFn: api.jobs.ingestionRuns })

  const [passwords, setPasswords] = React.useState({ current_password: '', new_password: '' })

  const toggleSource = useMutation({
    mutationFn: ({ slug, enabled }: { slug: string; enabled: boolean }) =>
      api.jobs.toggleSource(slug, enabled),
    onSuccess: () => {
      toast.success('Source updated')
      void queryClient.invalidateQueries({ queryKey: ['job-sources'] })
      void queryClient.invalidateQueries({ queryKey: ['system-status'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const checkHealth = useMutation({
    mutationFn: api.jobs.checkSourceHealth,
    onSuccess: (results) => {
      const ok = results.filter((item) => item.ok).length
      toast.success(`${ok} of ${results.length} sources reachable`)
      void queryClient.invalidateQueries({ queryKey: ['job-sources'] })
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const changePassword = useMutation({
    mutationFn: () => api.auth.changePassword(passwords),
    onSuccess: () => {
      setPasswords({ current_password: '', new_password: '' })
      toast.success('Password changed')
    },
    onError: (error: Error) => toast.error(error.message),
  })

  return (
    <>
      <PageHeader
        title="Settings"
        description="System status, job sources, AI usage and account security."
        actions={
          <Link href="/preferences">
            <Button variant="outline">Job preferences</Button>
          </Link>
        }
      />

      <Tabs defaultValue="system">
        <TabsList className="flex-wrap">
          <TabsTrigger value="system">System</TabsTrigger>
          <TabsTrigger value="sources">Job sources</TabsTrigger>
          <TabsTrigger value="ai">AI usage</TabsTrigger>
          <TabsTrigger value="observability">Agent runs</TabsTrigger>
          <TabsTrigger value="account">Account</TabsTrigger>
        </TabsList>

        <TabsContent value="system">
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Database className="h-4 w-4" /> Infrastructure
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {status.isLoading && <Skeleton className="h-24" />}
                {status.data && (
                  <>
                    <StatusRow label="Database" ok={status.data.database_ok} />
                    <StatusRow
                      label="Redis"
                      ok={status.data.redis_ok}
                      okText="Connected"
                      failText="Not configured — tasks run inline"
                      neutral={!status.data.redis_ok}
                    />
                    <Row label="Background jobs" value={humanize(status.data.queue_mode)} />
                    <Row label="API version" value={status.data.version} />
                  </>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Cpu className="h-4 w-4" /> AI configuration
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {config.isLoading && <Skeleton className="h-24" />}
                {config.data && (
                  <>
                    <Row label="LLM provider" value={config.data.llm.provider} />
                    <StatusRow
                      label="Provider key"
                      ok={config.data.llm.configured}
                      okText="Configured"
                      failText="Not set"
                      neutral={!config.data.llm.configured}
                    />
                    {config.data.llm.configured && (
                      <>
                        <Row label="Fast model" value={config.data.llm.fast_model} />
                        <Row label="Strong model" value={config.data.llm.strong_model} />
                      </>
                    )}
                    <Row label="Embeddings" value={config.data.embeddings.provider} />
                    <Row
                      label="Monthly budget"
                      value={`$${config.data.llm.monthly_budget_usd.toFixed(2)}`}
                    />

                    {config.data.llm.notice && (
                      <p className="mt-2 rounded-md bg-muted/60 p-3 text-xs text-muted-foreground">
                        {config.data.llm.notice}
                      </p>
                    )}
                    {config.data.embeddings.notice && (
                      <p className="rounded-md bg-muted/60 p-3 text-xs text-muted-foreground">
                        {config.data.embeddings.notice}
                      </p>
                    )}
                    <p className="text-xs text-muted-foreground">
                      API keys are set as environment variables on the server and are never
                      exposed here.
                    </p>
                  </>
                )}
              </CardContent>
            </Card>

            <Card className="md:col-span-2">
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Recent job discovery runs</CardTitle>
              </CardHeader>
              <CardContent>
                {!ingestion.data?.length && (
                  <p className="text-sm text-muted-foreground">No discovery runs yet.</p>
                )}
                <div className="space-y-2">
                  {ingestion.data?.slice(0, 6).map((run) => (
                    <div
                      key={run.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3 text-sm"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium">{run.source || 'all sources'}</p>
                        <p className="text-xs text-muted-foreground">
                          {run.jobs_fetched} fetched · {run.jobs_created} new ·{' '}
                          {run.duplicates_found} duplicates · {run.matches_scored} scored
                        </p>
                        {run.error && (
                          <p className="mt-1 line-clamp-2 text-xs text-destructive">{run.error}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge variant={run.status === 'SUCCESS' ? 'success' : 'destructive'}>
                          {run.status}
                        </Badge>
                        <span className="text-xs text-muted-foreground">
                          {relativeTime(run.created_at)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="sources">
          <Card>
            <CardHeader className="flex-row items-start justify-between space-y-0">
              <div>
                <CardTitle className="text-base">Job sources</CardTitle>
                <p className="mt-1 max-w-2xl text-xs text-muted-foreground">
                  Only public, documented APIs are used. JobPilot does not scrape login-walled or
                  bot-protected pages, and rate-limits every request.
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => checkHealth.mutate()}
                loading={checkHealth.isPending}
              >
                <RefreshCw className="h-3.5 w-3.5" /> Check health
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              {sources.isLoading && <Skeleton className="h-40" />}
              {sources.data?.map((source) => (
                <div
                  key={source.slug}
                  className="flex flex-wrap items-start justify-between gap-3 rounded-md border p-3"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-medium">{source.name}</p>
                      {source.requires_api_key && <Badge variant="muted">Needs API key</Badge>}
                      {!source.is_configured && <Badge variant="warning">Not configured</Badge>}
                      {source.last_health_ok === true && <Badge variant="success">Reachable</Badge>}
                      {source.last_health_ok === false && (
                        <Badge variant="destructive">Unreachable</Badge>
                      )}
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">{source.description}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {source.total_jobs_ingested.toLocaleString('en-IN')} jobs ingested
                      {source.last_run_at && ` · last run ${relativeTime(source.last_run_at)}`}
                    </p>
                    {source.last_error && (
                      <p className="mt-1 line-clamp-2 text-xs text-destructive">
                        {source.last_error}
                      </p>
                    )}
                  </div>

                  <Switch
                    checked={source.is_enabled}
                    disabled={!source.is_configured}
                    onCheckedChange={(checked) =>
                      toggleSource.mutate({ slug: source.slug, enabled: checked })
                    }
                    aria-label={`Toggle ${source.name}`}
                  />
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="ai">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">AI usage &amp; cost (last 30 days)</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {usage.isLoading && <Skeleton className="h-32" />}
              {usage.data && (
                <>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {[
                      ['Calls', usage.data.total_calls.toLocaleString('en-IN')],
                      ['Input tokens', usage.data.total_input_tokens.toLocaleString('en-IN')],
                      ['Output tokens', usage.data.total_output_tokens.toLocaleString('en-IN')],
                      ['Estimated cost', `$${usage.data.total_cost_usd.toFixed(4)}`],
                      ['Cache hit rate', `${usage.data.cache_hit_rate.toFixed(0)}%`],
                      ['Avg latency', `${usage.data.avg_latency_ms.toFixed(0)} ms`],
                      ['Month to date', `$${usage.data.month_to_date_usd.toFixed(4)}`],
                      ['Budget', `$${usage.data.monthly_budget_usd.toFixed(2)}`],
                    ].map(([label, value]) => (
                      <div key={String(label)} className="rounded-md border p-3">
                        <p className="text-xs text-muted-foreground">{label}</p>
                        <p className="mt-0.5 font-semibold tabular-nums">{value}</p>
                      </div>
                    ))}
                  </div>

                  {usage.data.budget_exhausted && (
                    <p className="rounded-md border border-warning/40 bg-warning/5 p-3 text-sm">
                      <CircleAlert className="mr-1.5 inline h-4 w-4 text-warning" />
                      The monthly AI budget is exhausted. All features continue to work using
                      deterministic analysis.
                    </p>
                  )}

                  {usage.data.total_calls === 0 && (
                    <p className="text-sm text-muted-foreground">
                      No AI calls recorded — everything so far has run deterministically at zero
                      cost.
                    </p>
                  )}

                  {usage.data.by_operation.length > 0 && (
                    <div>
                      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                        By operation
                      </p>
                      <div className="space-y-1.5">
                        {usage.data.by_operation.map((item) => (
                          <div
                            key={item.label}
                            className="flex items-center justify-between text-sm"
                          >
                            <span>{item.label}</span>
                            <span className="text-muted-foreground tabular-nums">
                              {item.count} calls · ${(item.rate ?? 0).toFixed(4)}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="observability">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Activity className="h-4 w-4" /> Agent execution log
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Every agent node run, with its inputs, outputs, duration and errors.
              </p>
            </CardHeader>
            <CardContent>
              {runs.isLoading && <Skeleton className="h-40" />}
              {runs.data?.length === 0 && (
                <p className="text-sm text-muted-foreground">No agent runs recorded yet.</p>
              )}
              <div className="space-y-2">
                {runs.data?.map((run) => (
                  <details key={run.id} className="rounded-md border p-3">
                    <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm">
                      <Badge
                        variant={
                          run.status === 'SUCCESS'
                            ? 'success'
                            : run.status === 'FAILED'
                              ? 'destructive'
                              : 'muted'
                        }
                      >
                        {run.status}
                      </Badge>
                      <span className="font-medium">{run.agent}</span>
                      <span className="text-muted-foreground">/ {run.node}</span>
                      <span className="ml-auto text-xs text-muted-foreground">
                        {run.duration_ms} ms · {formatDateTime(run.created_at)}
                      </span>
                    </summary>
                    <div className="mt-3 space-y-2 text-xs">
                      {run.error && (
                        <p className="rounded bg-destructive/10 p-2 text-destructive">{run.error}</p>
                      )}
                      <div>
                        <p className="mb-1 font-medium text-muted-foreground">Input</p>
                        <pre className="overflow-x-auto rounded bg-muted p-2">
                          {JSON.stringify(run.input_payload, null, 2)}
                        </pre>
                      </div>
                      <div>
                        <p className="mb-1 font-medium text-muted-foreground">Output</p>
                        <pre className="overflow-x-auto rounded bg-muted p-2">
                          {JSON.stringify(run.output_payload, null, 2)}
                        </pre>
                      </div>
                      {(run.input_tokens > 0 || run.output_tokens > 0) && (
                        <p className="text-muted-foreground">
                          {run.model} · {run.input_tokens} in / {run.output_tokens} out · $
                          {run.estimated_cost_usd.toFixed(5)}
                        </p>
                      )}
                    </div>
                  </details>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="account">
          <Card className="max-w-md">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <KeyRound className="h-4 w-4" /> Change password
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1.5">
                <Label htmlFor="current">Current password</Label>
                <Input
                  id="current"
                  type="password"
                  autoComplete="current-password"
                  value={passwords.current_password}
                  onChange={(event) =>
                    setPasswords((current) => ({ ...current, current_password: event.target.value }))
                  }
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="new">New password</Label>
                <Input
                  id="new"
                  type="password"
                  autoComplete="new-password"
                  value={passwords.new_password}
                  onChange={(event) =>
                    setPasswords((current) => ({ ...current, new_password: event.target.value }))
                  }
                />
                <p className="text-xs text-muted-foreground">
                  At least 8 characters, mixing letters with digits or symbols.
                </p>
              </div>
              <Button
                onClick={() => changePassword.mutate()}
                loading={changePassword.isPending}
                disabled={!passwords.current_password || !passwords.new_password}
              >
                Change password
              </Button>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-medium">{value}</span>
    </div>
  )
}

function StatusRow({
  label,
  ok,
  okText = 'Healthy',
  failText = 'Unavailable',
  neutral,
}: {
  label: string
  ok: boolean
  okText?: string
  failText?: string
  neutral?: boolean
}) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-muted-foreground">{label}</span>
      <span
        className={`inline-flex items-center gap-1.5 font-medium ${
          ok ? 'text-success' : neutral ? 'text-muted-foreground' : 'text-destructive'
        }`}
      >
        {ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
        {ok ? okText : failText}
      </span>
    </div>
  )
}
