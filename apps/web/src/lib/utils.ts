import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

import type { Recommendation, RemoteType } from './types'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Format an annual salary range using Indian conventions (LPA) where sensible. */
export function formatSalary(
  min?: number | null,
  max?: number | null,
  currency = 'INR',
): string {
  if (!min && !max) return 'Not disclosed'

  const format = (value: number) => {
    if (currency === 'INR') {
      if (value >= 100_000) {
        const lpa = value / 100_000
        return `${Number.isInteger(lpa) ? lpa : lpa.toFixed(1)} LPA`
      }
      return `₹${value.toLocaleString('en-IN')}`
    }
    const symbol = currency === 'USD' ? '$' : currency === 'EUR' ? '€' : `${currency} `
    return `${symbol}${value.toLocaleString('en-US')}`
  }

  if (min && max) {
    if (currency === 'INR') {
      const low = min / 100_000
      const high = max / 100_000
      return `${Number.isInteger(low) ? low : low.toFixed(1)}–${
        Number.isInteger(high) ? high : high.toFixed(1)
      } LPA`
    }
    return `${format(min)} – ${format(max)}`
  }
  return `${format((min ?? max)!)}+`
}

export function formatExperience(min?: number | null, max?: number | null): string {
  if (min === null || min === undefined) return 'Not specified'
  if (min === 0 && (max === 1 || max === null)) return 'Fresher'
  if (max !== null && max !== undefined && max !== min) return `${min}–${max} yrs`
  return `${min}+ yrs`
}

export function relativeTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  const seconds = Math.round((Date.now() - date.getTime()) / 1000)

  if (Number.isNaN(seconds)) return '—'
  if (Math.abs(seconds) < 60) return 'just now'

  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ['year', 31_536_000],
    ['month', 2_592_000],
    ['week', 604_800],
    ['day', 86_400],
    ['hour', 3_600],
    ['minute', 60],
  ]
  const formatter = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  for (const [unit, secondsInUnit] of units) {
    if (Math.abs(seconds) >= secondsInUnit) {
      return formatter.format(-Math.round(seconds / secondsInUnit), unit)
    }
  }
  return 'just now'
}

export function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** Convert an enum-ish token to a human label: `TECHNICAL_INTERVIEW` → `Technical Interview`. */
export function humanize(value?: string | null): string {
  if (!value) return ''
  return value
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (char) => char.toUpperCase())
}

export function initials(value: string): string {
  const words = value.trim().split(/\s+/).slice(0, 2)
  return words.map((word) => word[0]?.toUpperCase() ?? '').join('') || '?'
}

export const RECOMMENDATION_STYLES: Record<Recommendation, { label: string; className: string }> = {
  STRONG_APPLY: {
    label: 'Strong apply',
    className: 'bg-success/15 text-success border-success/30',
  },
  APPLY: { label: 'Apply', className: 'bg-primary/15 text-primary border-primary/30' },
  MAYBE: { label: 'Maybe', className: 'bg-warning/15 text-warning border-warning/30' },
  LOW_MATCH: {
    label: 'Low match',
    className: 'bg-muted text-muted-foreground border-border',
  },
  NOT_ELIGIBLE: {
    label: 'Not eligible',
    className: 'bg-destructive/15 text-destructive border-destructive/30',
  },
}

export function scoreColor(score: number): string {
  if (score >= 85) return 'text-success'
  if (score >= 70) return 'text-primary'
  if (score >= 55) return 'text-warning'
  return 'text-muted-foreground'
}

export function scoreRingColor(score: number): string {
  if (score >= 85) return 'stroke-success'
  if (score >= 70) return 'stroke-primary'
  if (score >= 55) return 'stroke-warning'
  return 'stroke-muted-foreground'
}

export const REMOTE_LABELS: Record<RemoteType, string> = {
  REMOTE: 'Remote',
  HYBRID: 'Hybrid',
  ONSITE: 'On-site',
  UNKNOWN: 'Not specified',
}

export const STATUS_STYLES: Record<string, string> = {
  SAVED: 'bg-muted text-muted-foreground',
  SHORTLISTED: 'bg-primary/15 text-primary',
  RESUME_READY: 'bg-accent text-accent-foreground',
  APPLIED: 'bg-chart-5/20 text-chart-5',
  OA: 'bg-warning/20 text-warning',
  INTERVIEW: 'bg-chart-2/20 text-chart-2',
  TECHNICAL_INTERVIEW: 'bg-chart-2/20 text-chart-2',
  HR_INTERVIEW: 'bg-chart-2/20 text-chart-2',
  OFFER: 'bg-success/20 text-success',
  REJECTED: 'bg-destructive/15 text-destructive',
  WITHDRAWN: 'bg-muted text-muted-foreground',
  ON_HOLD: 'bg-muted text-muted-foreground',
}

/** Split a comma-separated input into a trimmed list. */
export function splitList(value: string): string[] {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

export function pluralize(count: number, singular: string, plural?: string): string {
  return `${count} ${count === 1 ? singular : (plural ?? `${singular}s`)}`
}
