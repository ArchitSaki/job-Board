'use client'

import { useQuery } from '@tanstack/react-query'
import { Info, Lightbulb, TrendingDown, TrendingUp } from 'lucide-react'
import * as React from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { PageHeader } from '@/components/layout/app-shell'
import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  ErrorState,
  Progress,
  Skeleton,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { Breakdown, Insight } from '@/lib/types'
import { cn } from '@/lib/utils'

const CHART_COLORS = [
  'hsl(var(--chart-1))',
  'hsl(var(--chart-2))',
  'hsl(var(--chart-3))',
  'hsl(var(--chart-4))',
  'hsl(var(--chart-5))',
]

function ChartTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs shadow-md">
      <p className="font-medium">{label}</p>
      {payload.map((entry: any) => (
        <p key={entry.name} className="text-muted-foreground">
          {entry.name}: <span className="font-medium text-foreground">{entry.value}</span>
        </p>
      ))}
    </div>
  )
}

function BreakdownChart({ breakdown }: { breakdown: Breakdown }) {
  if (!breakdown.items.length) {
    return (
      <p className="py-8 text-center text-sm text-muted-foreground">
        Not enough data yet.
      </p>
    )
  }

  return (
    <ResponsiveContainer width="100%" height={Math.max(160, breakdown.items.length * 34)}>
      <BarChart data={breakdown.items} layout="vertical" margin={{ left: 8, right: 16 }}>
        <CartesianGrid horizontal={false} strokeOpacity={0.15} />
        <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
        <YAxis
          type="category"
          dataKey="label"
          width={110}
          tick={{ fontSize: 11 }}
          tickFormatter={(value: string) =>
            value.length > 16 ? `${value.slice(0, 15)}…` : value
          }
        />
        <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.08 }} />
        <Bar dataKey="count" name="Applications" radius={[0, 4, 4, 0]}>
          {breakdown.items.map((_, index) => (
            <Cell key={index} fill={CHART_COLORS[index % CHART_COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

function RateTable({ breakdown }: { breakdown: Breakdown }) {
  if (!breakdown.items.length) {
    return <p className="py-6 text-center text-sm text-muted-foreground">No data yet.</p>
  }

  return (
    <div className="space-y-2">
      {breakdown.items.map((item) => (
        <div key={item.label} className="space-y-1">
          <div className="flex items-center justify-between text-sm">
            <span className="truncate">{item.label}</span>
            <span className="flex items-center gap-2 text-muted-foreground">
              {item.rate != null ? `${item.rate.toFixed(0)}%` : '—'}
              <span className="text-[11px]">n={item.sample_size}</span>
              {!item.is_significant && (
                <Badge variant="muted" className="text-[10px]">
                  low sample
                </Badge>
              )}
            </span>
          </div>
          <Progress value={item.rate ?? 0} className="h-1.5" />
        </div>
      ))}
    </div>
  )
}

function InsightCard({ insight }: { insight: Insight }) {
  const Icon =
    insight.sentiment === 'positive'
      ? TrendingUp
      : insight.sentiment === 'negative'
        ? TrendingDown
        : Info

  return (
    <div
      className={cn(
        'rounded-md border p-3',
        insight.sentiment === 'positive' && 'border-success/30 bg-success/5',
        insight.sentiment === 'negative' && 'border-warning/30 bg-warning/5',
      )}
    >
      <div className="flex items-start gap-2">
        <Icon
          className={cn(
            'mt-0.5 h-4 w-4 shrink-0',
            insight.sentiment === 'positive' && 'text-success',
            insight.sentiment === 'negative' && 'text-warning',
            insight.sentiment === 'neutral' && 'text-muted-foreground',
          )}
        />
        <div className="min-w-0">
          <p className="text-sm font-medium">{insight.title}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">{insight.detail}</p>
          <div className="mt-1.5 flex items-center gap-2">
            <Badge variant="muted" className="text-[10px]">
              n = {insight.sample_size}
            </Badge>
            {!insight.is_significant && (
              <Badge variant="warning" className="text-[10px]">
                Not statistically reliable
              </Badge>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

export default function AnalyticsPage() {
  const analytics = useQuery({ queryKey: ['analytics'], queryFn: api.analytics.overview })

  if (analytics.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-1/3" />
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {Array.from({ length: 8 }).map((_, index) => (
            <Skeleton key={index} className="h-20" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    )
  }

  if (analytics.isError || !analytics.data) {
    return (
      <ErrorState
        message={(analytics.error as Error)?.message}
        onRetry={() => void analytics.refetch()}
      />
    )
  }

  const data = analytics.data
  const timeSeries = data.applications_over_time.points.filter((point) => point.value > 0)

  return (
    <>
      <PageHeader
        title="Analytics"
        description={`Every rate below shows the sample size it came from. Percentages are flagged as unreliable below ${data.min_sample_size} applications.`}
      />

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {data.metrics.map((metric) => (
          <Card key={metric.key} className="p-4">
            <p className="text-xs uppercase tracking-wide text-muted-foreground">{metric.label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">
              {metric.unit === 'percent'
                ? `${metric.value.toFixed(0)}%`
                : metric.unit === 'days'
                  ? `${metric.value.toFixed(1)}d`
                  : metric.value.toLocaleString('en-IN')}
            </p>
            <div className="mt-1 flex items-center gap-1.5">
              <span className="text-[11px] text-muted-foreground">n={metric.sample_size}</span>
              {!metric.is_significant && metric.unit === 'percent' && (
                <Badge variant="warning" className="text-[9px]">
                  low sample
                </Badge>
              )}
            </div>
          </Card>
        ))}
      </div>

      {data.insights.length > 0 && (
        <Card className="mb-6">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Lightbulb className="h-4 w-4 text-warning" /> Insights
            </CardTitle>
            <p className="text-xs text-muted-foreground">
              Derived directly from your tracked data — never generated or guessed.
            </p>
          </CardHeader>
          <CardContent className="space-y-2">
            {data.insights.map((insight, index) => (
              <InsightCard key={index} insight={insight} />
            ))}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Applications over time</CardTitle>
          </CardHeader>
          <CardContent>
            {timeSeries.length === 0 ? (
              <EmptyState title="No applications yet" className="border-0 py-8" />
            ) : (
              <ResponsiveContainer width="100%" height={220}>
                <LineChart data={data.applications_over_time.points}>
                  <CartesianGrid strokeOpacity={0.15} />
                  <XAxis
                    dataKey="date"
                    tick={{ fontSize: 10 }}
                    tickFormatter={(value: string) => value.slice(5)}
                    minTickGap={24}
                  />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={28} />
                  <Tooltip content={<ChartTooltip />} />
                  <Line
                    type="monotone"
                    dataKey="value"
                    name="Applications"
                    stroke="hsl(var(--chart-1))"
                    strokeWidth={2}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Conversion funnel</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {data.funnel.map((stage) => (
              <div key={stage.stage} className="space-y-1">
                <div className="flex items-center justify-between text-sm">
                  <span>{stage.stage}</span>
                  <span className="flex items-center gap-2 tabular-nums">
                    <span className="font-medium">{stage.count}</span>
                    {stage.conversion_from_previous != null && (
                      <span className="text-xs text-muted-foreground">
                        {stage.conversion_from_previous.toFixed(0)}%
                      </span>
                    )}
                  </span>
                </div>
                <Progress
                  value={
                    data.funnel[0].count > 0 ? (stage.count / data.funnel[0].count) * 100 : 0
                  }
                  className="h-2"
                />
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Match score distribution</CardTitle>
          </CardHeader>
          <CardContent>
            <BreakdownChart breakdown={data.match_score_distribution} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Match score vs response rate</CardTitle>
            <p className="text-xs text-muted-foreground">
              Does applying to higher-scoring jobs actually get more replies?
            </p>
          </CardHeader>
          <CardContent>
            <RateTable breakdown={data.match_score_vs_response} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Applications by role</CardTitle>
          </CardHeader>
          <CardContent>
            <BreakdownChart breakdown={data.applications_by_role} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Response rate by source</CardTitle>
          </CardHeader>
          <CardContent>
            <RateTable breakdown={data.applications_by_source} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Applications by company</CardTitle>
          </CardHeader>
          <CardContent>
            <BreakdownChart breakdown={data.applications_by_company} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Applications by location</CardTitle>
          </CardHeader>
          <CardContent>
            <BreakdownChart breakdown={data.applications_by_location} />
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Skill gaps on rejected applications</CardTitle>
            <p className="text-xs text-muted-foreground">
              Correlation only — employers rarely state a reason for rejection.
            </p>
          </CardHeader>
          <CardContent>
            {data.skill_gaps.items.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No rejections tracked yet.
              </p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {data.skill_gaps.items.map((item) => (
                  <Badge key={item.label} variant="muted" className="gap-1.5">
                    {item.label}
                    <span className="text-[10px] opacity-70">×{item.count}</span>
                  </Badge>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  )
}
