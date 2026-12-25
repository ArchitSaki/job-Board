/**
 * Types mirroring the API's Pydantic schemas.
 *
 * Kept hand-written (rather than generated) so the frontend has a single,
 * readable contract; `pnpm typecheck` catches drift when a field is renamed.
 */

export type RemoteType = 'ONSITE' | 'HYBRID' | 'REMOTE' | 'UNKNOWN'

export type EmploymentType =
  | 'FULL_TIME'
  | 'PART_TIME'
  | 'INTERNSHIP'
  | 'CONTRACT'
  | 'TEMPORARY'
  | 'FRESHER'
  | 'UNKNOWN'

export type Seniority = 'INTERN' | 'ENTRY' | 'MID' | 'SENIOR' | 'LEAD' | 'UNKNOWN'

export type Recommendation =
  | 'STRONG_APPLY'
  | 'APPLY'
  | 'MAYBE'
  | 'LOW_MATCH'
  | 'NOT_ELIGIBLE'

export type ApplicationStatus =
  | 'SAVED'
  | 'SHORTLISTED'
  | 'RESUME_READY'
  | 'APPLIED'
  | 'OA'
  | 'INTERVIEW'
  | 'TECHNICAL_INTERVIEW'
  | 'HR_INTERVIEW'
  | 'OFFER'
  | 'REJECTED'
  | 'WITHDRAWN'
  | 'ON_HOLD'

export type InterviewType =
  | 'HR'
  | 'TECHNICAL'
  | 'DSA'
  | 'SYSTEM_DESIGN'
  | 'AI_ML'
  | 'MANAGERIAL'
  | 'FINAL'

export type InterviewResult = 'PENDING' | 'PASSED' | 'FAILED' | 'CANCELLED' | 'NO_SHOW'

export type ReminderType =
  | 'APPLICATION_FOLLOW_UP'
  | 'OA_DEADLINE'
  | 'INTERVIEW'
  | 'RECRUITER_FOLLOW_UP'
  | 'REFERRAL_FOLLOW_UP'
  | 'CUSTOM'

export type ReminderStatus = 'PENDING' | 'DONE' | 'DISMISSED'

export type ResumeVersionStatus = 'DRAFT' | 'APPROVED' | 'EXPORTED' | 'ARCHIVED'

export type SkillCategory =
  | 'PROGRAMMING_LANGUAGE'
  | 'FRAMEWORK'
  | 'AI_ML'
  | 'DATABASE'
  | 'CLOUD'
  | 'DEVOPS'
  | 'TOOL'
  | 'SOFT_SKILL'
  | 'OTHER'

export type ProficiencyLevel = 'BEGINNER' | 'INTERMEDIATE' | 'ADVANCED' | 'EXPERT'

export type ProvenanceType =
  | 'experience'
  | 'project'
  | 'skill'
  | 'education'
  | 'certification'
  | 'achievement'
  | 'profile'
  | 'unverified'

// ------------------------------------------------------------------ common
export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface MessageResponse {
  message: string
  detail?: string | null
}

export interface TaskAccepted {
  task_id: string
  agent_run_id?: string | null
  status: string
  message: string
  executed_inline: boolean
}

// -------------------------------------------------------------------- auth
export interface User {
  id: string
  email: string
  full_name: string
  is_active: boolean
  is_superuser: boolean
  created_at: string
  last_login_at?: string | null
}

export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export interface AuthResponse {
  user: User
  tokens: TokenPair
}

// ----------------------------------------------------------------- profile
export interface Education {
  id: string
  degree: string
  branch: string
  college: string
  university: string
  graduation_year?: number | null
  start_year?: number | null
  cgpa?: number | null
  cgpa_scale: number
  percentage?: number | null
  location: string
  coursework: string[]
  sort_order: number
}

export interface Experience {
  id: string
  company: string
  title: string
  location: string
  employment_type: EmploymentType
  start_date?: string | null
  end_date?: string | null
  is_current: boolean
  responsibilities: string[]
  achievements: string[]
  technologies: string[]
  sort_order: number
}

export interface Skill {
  id: string
  name: string
  normalized_name: string
  category: SkillCategory
  proficiency: ProficiencyLevel
  years?: number | null
  is_verified: boolean
}

export interface Project {
  id: string
  name: string
  description: string
  architecture: string
  technologies: string[]
  responsibilities: string[]
  outcomes: string[]
  github_url: string
  demo_url: string
  start_date?: string | null
  end_date?: string | null
  sort_order: number
}

export interface Certification {
  id: string
  name: string
  issuer: string
  issue_date?: string | null
  expiry_date?: string | null
  credential_id: string
  url: string
  sort_order: number
}

export interface Achievement {
  id: string
  category: string
  title: string
  description: string
  date_awarded?: string | null
  url: string
  sort_order: number
}

export interface Preference {
  id: string
  target_roles: string[]
  locations: string[]
  remote_preference: RemoteType
  min_salary?: number | null
  salary_currency: string
  max_experience_years: number
  employment_types: EmploymentType[]
  company_sizes: string[]
  industries: string[]
  excluded_companies: string[]
  graduation_year?: number | null
  match_weights: Record<string, number>
  disabled_sources: string[]
}

export interface Profile {
  id: string
  full_name: string
  email: string
  phone: string
  linkedin_url: string
  github_url: string
  portfolio_url: string
  location: string
  country: string
  headline: string
  summary: string
  years_of_experience: number
  educations: Education[]
  experiences: Experience[]
  skills: Skill[]
  projects: Project[]
  certifications: Certification[]
  achievements: Achievement[]
  preference?: Preference | null
}

export interface ProfileCompleteness {
  score: number
  missing: string[]
  ready_for_matching: boolean
  ready_for_tailoring: boolean
}

// -------------------------------------------------------------------- jobs
export interface JobMatch {
  id: string
  match_score: number
  rank_score: number
  recommendation: Recommendation
  confidence: number
  component_scores: Record<string, number>
  weights_used: Record<string, number>
  strengths: string[]
  missing_requirements: string[]
  concerns: string[]
  matched_skills: string[]
  explanation: string
  scorer: string
  updated_at: string
}

export interface JobAnalysis {
  id: string
  role_type: string[]
  seniority: Seniority
  required_skills: string[]
  preferred_skills: string[]
  required_experience: string[]
  education_requirements: string[]
  responsibilities: string[]
  nice_to_have: string[]
  technical_keywords: string[]
  soft_skills: string[]
  location_requirements: string[]
  salary_information: string[]
  graduation_requirements: string[]
  application_deadline?: string | null
  analyzer: string
  model: string
  updated_at: string
}

export interface DuplicateInfo {
  source_count: number
  sources: string[]
  confidence: number
  reason: string
}

export interface JobSummary {
  id: string
  external_id: string
  source: string
  source_url: string
  application_url: string
  company: string
  company_logo: string
  title: string
  location: string
  country: string
  remote_type: RemoteType
  employment_type: EmploymentType
  seniority: Seniority
  experience_min?: number | null
  experience_max?: number | null
  salary_min?: number | null
  salary_max?: number | null
  salary_currency: string
  salary_period: string
  skills: string[]
  posting_date?: string | null
  closing_date?: string | null
  is_active: boolean
  created_at: string
  match?: JobMatch | null
  duplicates?: DuplicateInfo | null
  is_saved: boolean
  application_id?: string | null
  application_status?: string | null
}

export interface JobDetail extends JobSummary {
  description: string
  company_url: string
  department: string
  industry: string
  job_type: string
  education_requirements: string[]
  graduation_years: number[]
  normalized_job_data: Record<string, unknown>
  analysis?: JobAnalysis | null
}

export interface JobSearchFilters {
  query?: string
  roles?: string[]
  companies?: string[]
  locations?: string[]
  skills?: string[]
  sources?: string[]
  remote_types?: RemoteType[]
  employment_types?: EmploymentType[]
  seniorities?: Seniority[]
  min_salary?: number | null
  max_experience_years?: number | null
  graduation_year?: number | null
  posted_within_days?: number | null
  min_match_score?: number | null
  only_saved?: boolean
  include_inactive?: boolean
  sort_by?: string
  sort_dir?: string
  page?: number
  page_size?: number
}

export interface ParsedQuery {
  filters: JobSearchFilters
  parser: string
  interpretation: string
  unparsed_terms: string[]
}

export interface NaturalSearchResponse {
  parsed: ParsedQuery
  results: Page<JobSummary>
}

export interface JobSource {
  id: string
  slug: string
  name: string
  description: string
  homepage: string
  is_enabled: boolean
  requires_api_key: boolean
  is_configured: boolean
  last_health_ok?: boolean | null
  last_health_checked_at?: string | null
  last_run_at?: string | null
  last_error: string
  total_jobs_ingested: number
}

export interface SavedSearch {
  id: string
  name: string
  query_text: string
  filters: JobSearchFilters
  is_alert: boolean
  last_run_at?: string | null
  last_result_count: number
  created_at: string
}

export interface IngestionRun {
  id: string
  source: string
  status: string
  queries: string[]
  jobs_fetched: number
  jobs_created: number
  jobs_updated: number
  duplicates_found: number
  matches_scored: number
  duration_ms: number
  error: string
  created_at: string
  finished_at?: string | null
}

// ----------------------------------------------------------------- resumes
export interface ResumeBullet {
  text: string
  source_type: ProvenanceType
  source_id: string
  verified: boolean
  similarity: number
}

export interface ResumeDocument {
  header: {
    name: string
    email: string
    phone: string
    location: string
    linkedin_url: string
    github_url: string
    portfolio_url: string
  }
  summary?: ResumeBullet | null
  skill_groups: { category: string; skills: string[] }[]
  experiences: {
    source_id: string
    company: string
    title: string
    location: string
    employment_type: string
    start_date: string
    end_date: string
    is_current: boolean
    bullets: ResumeBullet[]
    technologies: string[]
  }[]
  projects: {
    source_id: string
    name: string
    description: string
    technologies: string[]
    bullets: ResumeBullet[]
    github_url: string
    demo_url: string
  }[]
  education: {
    source_id: string
    degree: string
    branch: string
    college: string
    university: string
    graduation_year?: number | null
    cgpa?: number | null
    cgpa_scale: number
    location: string
  }[]
  certifications: { source_id: string; name: string; issuer: string; issue_date: string; url: string }[]
  achievements: { source_id: string; title: string; description: string; category: string }[]
  section_order: string[]
}

export interface Resume {
  id: string
  name: string
  is_master: boolean
  content: ResumeDocument
  plain_text: string
  source_filename: string
  created_at: string
  updated_at: string
}

export interface RejectedClaim {
  text: string
  reason: string
  section: string
  closest_source: string
  similarity: number
}

export interface ATSKeyword {
  keyword: string
  in_resume: boolean
  occurrences: number
  importance: number
  kind: 'required' | 'preferred' | 'contextual'
}

export interface ATSIssue {
  severity: 'info' | 'warning' | 'error'
  code: string
  message: string
  suggestion: string
}

export interface ATSReport {
  overall_score: number
  keyword_score: number
  section_score: number
  formatting_score: number
  experience_relevance: number
  skills_relevance: number
  matched_keywords: ATSKeyword[]
  missing_keywords: ATSKeyword[]
  issues: ATSIssue[]
  suggestions: string[]
  sections_present: string[]
  sections_missing: string[]
  word_count: number
  disclaimer: string
}

export interface ResumeVersion {
  id: string
  resume_id: string
  job_id?: string | null
  label: string
  version_number: number
  status: ResumeVersionStatus
  content: ResumeDocument
  plain_text: string
  provenance: (ResumeBullet & { section?: string })[]
  rejected_claims: RejectedClaim[]
  changes: string[]
  ats_score?: number | null
  ats_report: Partial<ATSReport>
  generator: string
  model: string
  prompt_version: string
  approved_at?: string | null
  exported_at?: string | null
  export_paths: Record<string, string>
  created_at: string
}

// ------------------------------------------------------------ applications
export interface ApplicationEvent {
  id: string
  event_type: string
  from_status: string
  to_status: string
  title: string
  body: string
  payload: Record<string, unknown>
  occurred_at: string
  created_at: string
}

export interface Interview {
  id: string
  application_id?: string | null
  company: string
  role: string
  interview_type: InterviewType
  round_number: number
  scheduled_at?: string | null
  duration_minutes?: number | null
  mode: string
  interviewer: string
  questions: { question?: string; topic?: string; answered_well?: boolean }[]
  feedback: string
  preparation_notes: string
  result: InterviewResult
  created_at: string
}

export interface Application {
  id: string
  job_id: string
  resume_version_id?: string | null
  status: ApplicationStatus
  board_position: number
  applied_at?: string | null
  first_response_at?: string | null
  closed_at?: string | null
  cover_letter: string
  application_url: string
  source: string
  referral_name: string
  referral_contact: string
  notes: string
  next_action: string
  next_action_date?: string | null
  match_score_at_apply?: number | null
  created_at: string
  updated_at: string
  job?: JobSummary | null
}

export interface ApplicationDetail extends Application {
  events: ApplicationEvent[]
  interviews: Interview[]
}

export interface KanbanColumn {
  status: ApplicationStatus
  label: string
  applications: Application[]
  count: number
}

export interface KanbanBoard {
  columns: KanbanColumn[]
  terminal: KanbanColumn[]
  total: number
}

export interface Reminder {
  id: string
  application_id?: string | null
  interview_id?: string | null
  reminder_type: ReminderType
  title: string
  notes: string
  due_at: string
  status: ReminderStatus
  completed_at?: string | null
  created_at: string
}

export interface TodayActions {
  overdue: Reminder[]
  due_today: Reminder[]
  upcoming: Reminder[]
  interviews_this_week: Interview[]
  applications_needing_follow_up: Application[]
  summary: string[]
}

export interface Notification {
  id: string
  notification_type: string
  title: string
  body: string
  link: string
  payload: Record<string, unknown>
  is_read: boolean
  created_at: string
}

// --------------------------------------------------------------- analytics
export interface Metric {
  key: string
  label: string
  value: number
  unit: string
  sample_size: number
  is_significant: boolean
  hint: string
}

export interface TimeSeriesPoint {
  date: string
  value: number
  label: string
}

export interface TimeSeries {
  key: string
  label: string
  points: TimeSeriesPoint[]
  total: number
}

export interface BreakdownItem {
  label: string
  count: number
  rate?: number | null
  sample_size: number
  is_significant: boolean
}

export interface Breakdown {
  key: string
  label: string
  items: BreakdownItem[]
  sample_size: number
}

export interface Insight {
  title: string
  detail: string
  sample_size: number
  is_significant: boolean
  sentiment: 'positive' | 'negative' | 'neutral'
  evidence: Record<string, unknown>
}

export interface FunnelStage {
  stage: string
  count: number
  conversion_from_previous?: number | null
  conversion_from_applied?: number | null
}

export interface AnalyticsOverview {
  metrics: Metric[]
  funnel: FunnelStage[]
  applications_over_time: TimeSeries
  applications_by_role: Breakdown
  applications_by_company: Breakdown
  applications_by_location: Breakdown
  applications_by_source: Breakdown
  match_score_distribution: Breakdown
  match_score_vs_response: Breakdown
  skill_gaps: Breakdown
  insights: Insight[]
  min_sample_size: number
  generated_at: string
}

export interface DashboardCard {
  key: string
  label: string
  value: number
  unit: string
  delta?: number | null
  hint: string
}

export interface TopJob {
  id: string
  company: string
  company_logo: string
  title: string
  location: string
  remote_type: RemoteType
  salary_min?: number | null
  salary_max?: number | null
  salary_currency: string
  source: string
  application_url: string
  posting_date?: string | null
  match_score: number
  recommendation: Recommendation
  strengths: string[]
  missing_requirements: string[]
  explanation: string
  is_saved: boolean
  source_count: number
}

export interface DashboardSummary {
  cards: DashboardCard[]
  top_jobs_today: TopJob[]
  today_actions_summary: string[]
  recent_events: Record<string, string>[]
  profile_completeness: number
  last_ingestion_at?: string | null
  generated_at: string
}

// ------------------------------------------------------------ observability
export interface AgentRun {
  id: string
  trace_id: string
  agent: string
  node: string
  status: string
  input_payload: Record<string, unknown>
  output_payload: Record<string, unknown>
  model: string
  provider: string
  input_tokens: number
  output_tokens: number
  estimated_cost_usd: number
  duration_ms: number
  retries: number
  error: string
  created_at: string
  finished_at?: string | null
}

export interface AIUsageSummary {
  total_calls: number
  total_input_tokens: number
  total_output_tokens: number
  total_cost_usd: number
  cache_hit_rate: number
  avg_latency_ms: number
  by_model: BreakdownItem[]
  by_operation: BreakdownItem[]
  monthly_budget_usd: number
  month_to_date_usd: number
  budget_exhausted: boolean
}

export interface SystemStatus {
  database_ok: boolean
  redis_ok: boolean
  queue_mode: string
  llm_provider: string
  llm_configured: boolean
  embedding_provider: string
  sources: {
    slug: string
    name: string
    enabled: boolean
    configured: boolean
    requires_api_key: boolean
    healthy?: boolean | null
    jobs_ingested: number
    last_error: string
  }[]
  version: string
}

export interface SystemConfig {
  app_env: string
  llm: {
    provider: string
    configured: boolean
    fast_model: string
    strong_model: string
    monthly_budget_usd: number
    budget_exhausted: boolean
    notice: string
  }
  embeddings: { provider: string; dimensions: number; notice: string }
  queue: { mode: string; tasks: string[] }
  limits: { max_upload_mb: number; rate_limit_per_minute: number; min_sample_size: number }
  sources_enabled: string[]
}
