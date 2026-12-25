/**
 * Typed API client.
 *
 * Handles token storage, automatic refresh on 401, and unwraps the API's error
 * envelope into a thrown `ApiError` carrying a message the UI can display.
 */

import type {
  AIUsageSummary,
  AgentRun,
  AnalyticsOverview,
  Application,
  ApplicationDetail,
  ApplicationStatus,
  ATSReport,
  AuthResponse,
  Achievement,
  Certification,
  DashboardSummary,
  Education,
  Experience,
  IngestionRun,
  Interview,
  JobAnalysis,
  JobDetail,
  JobMatch,
  JobSearchFilters,
  JobSource,
  JobSummary,
  KanbanBoard,
  MessageResponse,
  NaturalSearchResponse,
  Notification,
  Page,
  ParsedQuery,
  Preference,
  Profile,
  ProfileCompleteness,
  Project,
  Reminder,
  Resume,
  ResumeDocument,
  ResumeVersion,
  SavedSearch,
  Skill,
  SystemConfig,
  SystemStatus,
  TaskAccepted,
  TodayActions,
  TokenPair,
  User,
} from './types'

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, '') ?? 'http://localhost:8000'

const ACCESS_TOKEN_KEY = 'jobpilot.access_token'
const REFRESH_TOKEN_KEY = 'jobpilot.refresh_token'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string = 'error',
    readonly detail?: unknown,
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** True when the user needs to sign in again. */
  get isAuthError() {
    return this.status === 401
  }
}

// ------------------------------------------------------------------ tokens
export const tokenStore = {
  get access() {
    if (typeof window === 'undefined') return null
    return window.localStorage.getItem(ACCESS_TOKEN_KEY)
  },
  get refresh() {
    if (typeof window === 'undefined') return null
    return window.localStorage.getItem(REFRESH_TOKEN_KEY)
  },
  set(tokens: TokenPair) {
    if (typeof window === 'undefined') return
    window.localStorage.setItem(ACCESS_TOKEN_KEY, tokens.access_token)
    window.localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token)
  },
  clear() {
    if (typeof window === 'undefined') return
    window.localStorage.removeItem(ACCESS_TOKEN_KEY)
    window.localStorage.removeItem(REFRESH_TOKEN_KEY)
  },
}

let refreshInFlight: Promise<boolean> | null = null

/** Refresh the access token, de-duplicating concurrent attempts. */
async function refreshTokens(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight

  refreshInFlight = (async () => {
    const refresh = tokenStore.refresh
    if (!refresh) return false
    try {
      const response = await fetch(`${API_URL}/api/v1/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      })
      if (!response.ok) return false
      tokenStore.set((await response.json()) as TokenPair)
      return true
    } catch {
      return false
    } finally {
      refreshInFlight = null
    }
  })()

  return refreshInFlight
}

interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  /** Internal: prevents infinite refresh recursion. */
  _retried?: boolean
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers, _retried, ...rest } = options

  const isFormData = body instanceof FormData
  const requestHeaders: Record<string, string> = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...((headers as Record<string, string>) ?? {}),
  }

  const token = tokenStore.access
  if (token) requestHeaders.Authorization = `Bearer ${token}`

  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...rest,
      headers: requestHeaders,
      body: isFormData ? body : body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(
      'Could not reach the API. Check that the backend is running.',
      0,
      'network_error',
    )
  }

  if (response.status === 401 && !_retried && tokenStore.refresh) {
    if (await refreshTokens()) {
      return request<T>(path, { ...options, _retried: true })
    }
    tokenStore.clear()
  }

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`
    let code = 'error'
    let detail: unknown
    try {
      const payload = await response.json()
      if (payload?.error) {
        message = payload.error.message ?? message
        code = payload.error.code ?? code
        detail = payload.error.detail
        if (Array.isArray(detail) && detail.length > 0) {
          const fieldMsgs = detail
            .map((d: { field?: string; message?: string }) =>
              d.field ? `${d.field}: ${d.message}` : d.message ?? '',
            )
            .filter(Boolean)
            .join(', ')
          if (fieldMsgs) {
            message = `${message} (${fieldMsgs})`
          }
        }
      } else if (payload?.detail) {
        message = typeof payload.detail === 'string' ? payload.detail : message
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(message, response.status, code, detail)
  }

  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) return (await response.blob()) as T
  return (await response.json()) as T
}

function query(params: Record<string, unknown>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  const serialised = search.toString()
  return serialised ? `?${serialised}` : ''
}

/** Download a blob response as a file in the browser. */
async function download(path: string, body: unknown, fallbackName: string): Promise<void> {
  const token = tokenStore.access
  const response = await fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  })

  if (!response.ok) {
    let message = 'Export failed.'
    try {
      const payload = await response.json()
      message = payload?.error?.message ?? message
    } catch {
      /* ignore */
    }
    throw new ApiError(message, response.status)
  }

  const disposition = response.headers.get('content-disposition') ?? ''
  const match = /filename="?([^"]+)"?/.exec(disposition)
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = match?.[1] ?? fallbackName
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

// -------------------------------------------------------------------- API
export const api = {
  auth: {
    register: (body: { email: string; password: string; full_name?: string }) =>
      request<AuthResponse>('/api/v1/auth/register', { method: 'POST', body }),
    login: (body: { email: string; password: string }) =>
      request<AuthResponse>('/api/v1/auth/login', { method: 'POST', body }),
    me: () => request<User>('/api/v1/auth/me'),
    changePassword: (body: { current_password: string; new_password: string }) =>
      request<MessageResponse>('/api/v1/auth/change-password', { method: 'POST', body }),
  },

  profile: {
    get: () => request<Profile>('/api/v1/profile'),
    update: (body: Partial<Profile>) =>
      request<Profile>('/api/v1/profile', { method: 'PUT', body }),
    completeness: () => request<ProfileCompleteness>('/api/v1/profile/completeness'),

    preferences: {
      get: () => request<Preference>('/api/v1/profile/preferences'),
      update: (body: Partial<Preference>) =>
        request<Preference>('/api/v1/profile/preferences', { method: 'PUT', body }),
    },

    education: {
      add: (body: Partial<Education>) =>
        request<Education>('/api/v1/profile/education', { method: 'POST', body }),
      update: (id: string, body: Partial<Education>) =>
        request<Education>(`/api/v1/profile/education/${id}`, { method: 'PUT', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/education/${id}`, { method: 'DELETE' }),
    },

    experience: {
      add: (body: Partial<Experience>) =>
        request<Experience>('/api/v1/profile/experience', { method: 'POST', body }),
      update: (id: string, body: Partial<Experience>) =>
        request<Experience>(`/api/v1/profile/experience/${id}`, { method: 'PUT', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/experience/${id}`, { method: 'DELETE' }),
    },

    skills: {
      add: (body: Partial<Skill>) =>
        request<Skill>('/api/v1/profile/skills', { method: 'POST', body }),
      addBulk: (body: Partial<Skill>[]) =>
        request<Skill[]>('/api/v1/profile/skills/bulk', { method: 'POST', body }),
      update: (id: string, body: Partial<Skill>) =>
        request<Skill>(`/api/v1/profile/skills/${id}`, { method: 'PUT', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/skills/${id}`, { method: 'DELETE' }),
    },

    projects: {
      add: (body: Partial<Project>) =>
        request<Project>('/api/v1/profile/projects', { method: 'POST', body }),
      update: (id: string, body: Partial<Project>) =>
        request<Project>(`/api/v1/profile/projects/${id}`, { method: 'PUT', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/projects/${id}`, { method: 'DELETE' }),
    },

    certifications: {
      add: (body: Partial<Certification>) =>
        request<Certification>('/api/v1/profile/certifications', { method: 'POST', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/certifications/${id}`, { method: 'DELETE' }),
    },

    achievements: {
      add: (body: Partial<Achievement>) =>
        request<Achievement>('/api/v1/profile/achievements', { method: 'POST', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/profile/achievements/${id}`, { method: 'DELETE' }),
    },
  },

  jobs: {
    list: (params: Record<string, unknown> = {}) =>
      request<Page<JobSummary>>(`/api/v1/jobs${query(params)}`),
    search: (filters: JobSearchFilters) =>
      request<Page<JobSummary>>('/api/v1/jobs/search', { method: 'POST', body: filters }),
    naturalSearch: (body: { query: string; page?: number; page_size?: number }) =>
      request<NaturalSearchResponse>('/api/v1/jobs/search/natural', { method: 'POST', body }),
    parseQuery: (body: { query: string }) =>
      request<ParsedQuery>('/api/v1/jobs/search/parse', { method: 'POST', body }),
    get: (id: string) => request<JobDetail>(`/api/v1/jobs/${id}`),
    analyze: (id: string, force = false) =>
      request<JobAnalysis>(`/api/v1/jobs/${id}/analyze${query({ force })}`, { method: 'POST' }),
    match: (id: string) => request<JobMatch>(`/api/v1/jobs/${id}/match`, { method: 'POST' }),
    save: (id: string) => request<MessageResponse>(`/api/v1/jobs/${id}/save`, { method: 'POST' }),
    unsave: (id: string) =>
      request<MessageResponse>(`/api/v1/jobs/${id}/save`, { method: 'DELETE' }),
    saved: (params: Record<string, unknown> = {}) =>
      request<Page<JobSummary>>(`/api/v1/jobs/saved${query(params)}`),
    discover: (body: Record<string, unknown> = {}) =>
      request<TaskAccepted>('/api/v1/jobs/discover', { method: 'POST', body }),
    ingestionRuns: () => request<IngestionRun[]>('/api/v1/jobs/ingestion-runs'),
    sources: () => request<JobSource[]>('/api/v1/jobs/sources'),
    toggleSource: (slug: string, isEnabled: boolean) =>
      request<JobSource>(`/api/v1/jobs/sources/${slug}`, {
        method: 'PATCH',
        body: { is_enabled: isEnabled },
      }),
    checkSourceHealth: () =>
      request<{ slug: string; name: string; ok: boolean; configured: boolean; message: string }[]>(
        '/api/v1/jobs/sources/health',
        { method: 'POST' },
      ),
    savedSearches: {
      list: () => request<SavedSearch[]>('/api/v1/jobs/saved-searches'),
      create: (body: { name: string; query_text?: string; filters: JobSearchFilters; is_alert?: boolean }) =>
        request<SavedSearch>('/api/v1/jobs/saved-searches', { method: 'POST', body }),
      remove: (id: string) =>
        request<MessageResponse>(`/api/v1/jobs/saved-searches/${id}`, { method: 'DELETE' }),
    },
  },

  resumes: {
    list: () => request<Resume[]>('/api/v1/resumes'),
    master: () => request<Resume>('/api/v1/resumes/master'),
    generateMaster: () => request<Resume>('/api/v1/resumes/generate', { method: 'POST' }),
    update: (id: string, body: { name?: string; content?: ResumeDocument }) =>
      request<Resume>(`/api/v1/resumes/${id}`, { method: 'PUT', body }),
    upload: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return request<{
        suggestions: Record<string, unknown>
        sections: Record<string, string>
        warnings: string[]
        notice: string
      }>('/api/v1/resumes/upload', { method: 'POST', body: form })
    },
    tailor: (body: { job_id: string; force?: boolean; include_projects?: boolean }) =>
      request<TaskAccepted>('/api/v1/resumes/tailor', { method: 'POST', body }),
    tailorSync: (body: { job_id: string; force?: boolean; include_projects?: boolean }) =>
      request<ResumeVersion>('/api/v1/resumes/tailor/sync', { method: 'POST', body }),
    versions: (params: Record<string, unknown> = {}) =>
      request<ResumeVersion[]>(`/api/v1/resumes/versions${query(params)}`),
    version: (id: string) => request<ResumeVersion>(`/api/v1/resumes/versions/${id}`),
    updateVersion: (id: string, body: { label?: string; content?: ResumeDocument }) =>
      request<ResumeVersion>(`/api/v1/resumes/versions/${id}`, { method: 'PUT', body }),
    approveVersion: (id: string) =>
      request<ResumeVersion>(`/api/v1/resumes/versions/${id}/approve`, {
        method: 'POST',
        body: { confirm: true },
      }),
    deleteVersion: (id: string) =>
      request<MessageResponse>(`/api/v1/resumes/versions/${id}`, { method: 'DELETE' }),
    exportVersion: (id: string, format: 'pdf' | 'docx' | 'txt') =>
      download(`/api/v1/resumes/versions/${id}/export`, { format }, `resume.${format}`),
    exportMaster: (format: 'pdf' | 'docx' | 'txt') =>
      download('/api/v1/resumes/master/export', { format }, `resume.${format}`),
    analyze: (body: { job_id: string; resume_id?: string; resume_version_id?: string }) =>
      request<ATSReport>('/api/v1/resumes/analyze', { method: 'POST', body }),
    stats: () =>
      request<{ total_versions: number; approved_versions: number; average_ats_score: number | null }>(
        '/api/v1/resumes/stats',
      ),
  },

  applications: {
    list: (params: Record<string, unknown> = {}) =>
      request<Page<Application>>(`/api/v1/applications${query(params)}`),
    create: (body: { job_id: string; status?: ApplicationStatus; notes?: string }) =>
      request<Application>('/api/v1/applications', { method: 'POST', body }),
    get: (id: string) => request<ApplicationDetail>(`/api/v1/applications/${id}`),
    update: (id: string, body: Partial<Application>) =>
      request<Application>(`/api/v1/applications/${id}`, { method: 'PATCH', body }),
    remove: (id: string) =>
      request<MessageResponse>(`/api/v1/applications/${id}`, { method: 'DELETE' }),
    markApplied: (
      id: string,
      body: { resume_version_id?: string; application_url?: string; notes?: string } = {},
    ) =>
      request<Application>(`/api/v1/applications/${id}/applied`, {
        method: 'POST',
        body: { confirm: true, ...body },
      }),
    board: () => request<KanbanBoard>('/api/v1/applications/board'),
    reorder: (status: ApplicationStatus, applicationIds: string[]) =>
      request<MessageResponse>('/api/v1/applications/board/reorder', {
        method: 'POST',
        body: { status, application_ids: applicationIds },
      }),
    today: () => request<TodayActions>('/api/v1/applications/today'),
    addNote: (id: string, body: string) =>
      request<ApplicationEventResponse>(`/api/v1/applications/${id}/notes`, {
        method: 'POST',
        body: { body },
      }),
  },

  interviews: {
    list: (params: Record<string, unknown> = {}) =>
      request<Interview[]>(`/api/v1/interviews${query(params)}`),
    create: (body: Partial<Interview>) =>
      request<Interview>('/api/v1/interviews', { method: 'POST', body }),
    update: (id: string, body: Partial<Interview>) =>
      request<Interview>(`/api/v1/interviews/${id}`, { method: 'PATCH', body }),
    remove: (id: string) =>
      request<MessageResponse>(`/api/v1/interviews/${id}`, { method: 'DELETE' }),
  },

  reminders: {
    list: (params: Record<string, unknown> = {}) =>
      request<Reminder[]>(`/api/v1/reminders${query(params)}`),
    create: (body: Partial<Reminder>) =>
      request<Reminder>('/api/v1/reminders', { method: 'POST', body }),
    update: (id: string, body: Partial<Reminder>) =>
      request<Reminder>(`/api/v1/reminders/${id}`, { method: 'PATCH', body }),
    remove: (id: string) =>
      request<MessageResponse>(`/api/v1/reminders/${id}`, { method: 'DELETE' }),
  },

  analytics: {
    overview: () => request<AnalyticsOverview>('/api/v1/analytics'),
    dashboard: () => request<DashboardSummary>('/api/v1/dashboard'),
    interviews: () =>
      request<{ total: number; upcoming: number; passed: number }>('/api/v1/analytics/interviews'),
  },

  notifications: {
    list: (params: Record<string, unknown> = {}) =>
      request<Notification[]>(`/api/v1/notifications${query(params)}`),
    markRead: (id: string) =>
      request<Notification>(`/api/v1/notifications/${id}/read`, { method: 'POST' }),
    markAllRead: () =>
      request<MessageResponse>('/api/v1/notifications/read-all', { method: 'POST' }),
  },

  observability: {
    agentRuns: (params: Record<string, unknown> = {}) =>
      request<AgentRun[]>(`/api/v1/observability/agent-runs${query(params)}`),
    aiUsage: (days = 30) =>
      request<AIUsageSummary>(`/api/v1/observability/ai-usage${query({ days })}`),
  },

  system: {
    status: () => request<SystemStatus>('/api/v1/system/status'),
    config: () => request<SystemConfig>('/api/v1/system/config'),
    health: () => request<{ status: string }>('/health'),
  },
}

interface ApplicationEventResponse {
  id: string
  event_type: string
  title: string
  body: string
  occurred_at: string
}
