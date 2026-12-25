You are a senior staff-level AI engineer, full-stack engineer, product architect, and DevOps engineer.

I want you to build a production-quality AI-powered Job Search, Job Matching, Resume Tailoring, and Application Tracking platform.

The application is primarily for my personal use as a final-year Computer Engineering student looking for AI/ML/GenAI/SDE internships and fresher jobs in India, but the architecture should be designed so it can later support multiple users.

IMPORTANT:
- Do NOT create a toy/demo application.
- Do NOT stop after creating UI mockups.
- Do NOT use fake/mock job data in the final implementation unless explicitly marked as development fixtures.
- Build a functioning end-to-end system.
- Work incrementally.
- Before writing substantial code, inspect the repository and create a complete implementation plan.
- Then implement the system phase by phase.
- Run tests, linting, type checking and build checks after each major phase.
- If something is ambiguous, make a reasonable engineering decision and document it instead of stopping unnecessarily.
- Never claim something is implemented if it is not actually implemented.
- Never hardcode API keys, credentials, URLs, or secrets.
- Use environment variables for secrets.
- Follow website/API terms of service and robots.txt where applicable.
- Do not bypass CAPTCHAs, authentication, anti-bot protections, rate limits, or other access controls.
- Do not automatically submit job applications without explicit human confirmation.
- The system must be HUMAN-IN-THE-LOOP for final application submission.

==================================================
1. PRODUCT VISION
==================================================

Build an AI-powered job-search assistant that:

1. Discovers relevant jobs from permitted sources.
2. Normalizes job listings into a common schema.
3. Deduplicates the same job appearing on multiple sources.
4. Filters jobs based on user preferences.
5. Uses AI to analyze job descriptions.
6. Calculates a candidate-job match score.
7. Explains why a job is a good/bad match.
8. Identifies missing skills and requirements.
9. Generates a tailored resume based ONLY on the user's verified experience.
10. Provides ATS-oriented resume analysis.
11. Allows the user to review/edit the generated resume.
12. Tracks applications.
13. Tracks application status.
14. Tracks OA/interviews/rejections/offers.
15. Provides reminders and follow-ups.
16. Provides analytics about the job search.
17. Learns from application outcomes to improve recommendations.
18. Provides a unified dashboard.

The core workflow should be:

JOB DISCOVERY
    ↓
NORMALIZATION
    ↓
DEDUPLICATION
    ↓
JD ANALYSIS
    ↓
CANDIDATE MATCHING
    ↓
RANKING
    ↓
USER REVIEW
    ↓
RESUME TAILORING
    ↓
USER APPROVAL
    ↓
MANUAL APPLICATION
    ↓
TRACK APPLICATION
    ↓
OA / INTERVIEW / REJECTION / OFFER
    ↓
ANALYTICS
    ↓
IMPROVED RECOMMENDATIONS


==================================================
2. PRIMARY USER
==================================================

Initial user:

- Final-year Computer Engineering student
- Graduation year: 2027
- Based in India
- Interested in:
  - AI Engineer
  - ML Engineer
  - GenAI Engineer
  - LLM Engineer
  - Applied AI Engineer
  - Software Engineer
  - SDE
  - Backend Engineer
  - Python Engineer
  - Data Scientist
  - MLOps Engineer

Preferred locations should be configurable:

- Pune
- Bangalore
- Hyderabad
- Mumbai
- Delhi NCR
- Chennai
- Remote
- Anywhere in India

The user should be able to modify all of this from Settings.


==================================================
3. CORE PRODUCT MODULES
==================================================

Build the following modules:

A. Authentication
B. User Profile
C. Candidate Profile / Master Resume
D. Job Discovery
E. Job Source Connectors
F. Job Normalization
G. Job Deduplication
H. JD Analysis
I. Candidate-Job Matching
J. Job Ranking
K. Resume Tailoring
L. ATS Analysis
M. Resume Version Management
N. Application Tracking
O. Interview/OA Tracking
P. Reminder System
Q. Job Search Analytics
R. Notifications
S. Admin/Debugging tools
T. AI/Agent observability


==================================================
4. RECOMMENDED TECH STACK
==================================================

Use this stack unless there is a strong technical reason to change it.

Frontend:
- Next.js
- TypeScript
- React
- Tailwind CSS
- shadcn/ui
- TanStack Query where useful
- React Hook Form
- Zod

Backend:
- Python
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic

Database:
- PostgreSQL
- pgvector

Caching / background processing:
- Redis
- Celery OR another robust background-job system

AI orchestration:
- LangGraph

LLM:
- Provider abstraction supporting:
  - Anthropic
  - OpenAI
  - Google Gemini
- The actual provider should be configurable through environment variables.

Document processing:
- PDF parsing
- DOCX parsing
- Resume generation

Infrastructure:
- Docker
- Docker Compose for local development

Testing:
- Pytest
- Vitest/Jest as appropriate
- Playwright for important end-to-end flows

Code quality:
- Ruff
- Black
- MyPy where appropriate
- ESLint
- Prettier

Use strong typing throughout.


==================================================
5. REPOSITORY STRUCTURE
==================================================

Use a clean monorepo structure similar to:

/apps
    /web
    /api

/packages
    /shared
    /types

/services
    /workers

/infrastructure
    /docker
    /scripts

/docs

/tests

You may improve this structure if you have a better architecture, but keep clear separation between:

- frontend
- backend
- workers
- AI/agent logic
- database
- integrations
- shared schemas


==================================================
6. USER PROFILE
==================================================

Create a complete candidate profile.

Fields:

Personal:
- name
- email
- phone
- LinkedIn
- GitHub
- portfolio
- location

Education:
- degree
- branch
- college
- university
- graduation year
- CGPA

Experience:
- company
- title
- start date
- end date
- employment type
- verified responsibilities
- verified achievements
- technologies

Skills:
- programming languages
- frameworks
- AI/ML
- databases
- cloud
- DevOps
- tools

Projects:
- project name
- description
- technologies
- architecture
- responsibilities
- measurable outcomes
- GitHub URL
- demo URL

Certifications:
- name
- issuer
- date
- URL

Achievements:
- coding
- hackathons
- academic
- awards

Preferences:
- target roles
- locations
- remote preference
- minimum salary
- maximum experience
- job type
- company size
- industries

The candidate profile must become the SOURCE OF TRUTH.


==================================================
7. CRITICAL RESUME SAFETY RULE
==================================================

The AI MUST NEVER invent:

- skills
- experience
- employment
- projects
- certifications
- achievements
- metrics
- responsibilities
- technologies
- degrees
- job titles

The resume tailoring system can:

- reorder information
- rewrite wording
- improve clarity
- emphasize relevant experience
- change bullet ordering
- improve ATS keyword coverage
- shorten irrelevant sections
- tailor the summary

But it cannot create false information.

Every generated resume claim should be traceable to the Candidate Profile.

Implement provenance tracking where practical.

For example:

resume_bullet:
    text: "Built autonomous GitHub issue resolution system..."
    source_type: "experience"
    source_id: "experience_123"

If the AI wants to add a claim that cannot be traced to verified profile information, reject it.


==================================================
8. JOB DISCOVERY SYSTEM
==================================================

Create a pluggable JobSource interface.

Example conceptual interface:

JobSource:
    search_jobs()
    fetch_job()
    normalize_job()
    health_check()

Each source should be independently implemented.

Prioritize sources that provide:
- official APIs
- public feeds
- permitted public endpoints
- company career pages
- permitted job-board access

Do NOT:
- bypass CAPTCHA
- bypass login
- bypass anti-bot systems
- bypass rate limits
- scrape prohibited content
- violate terms of service

Start with a small number of legal/permitted sources and make the architecture extensible.

The user should be able to enable/disable sources.


==================================================
9. JOB DATA MODEL
==================================================

Normalize every job into:

Job:
- id
- external_id
- source
- source_url
- company
- company_logo
- title
- description
- location
- country
- remote_type
- employment_type
- experience_min
- experience_max
- salary_min
- salary_max
- salary_currency
- skills
- education_requirements
- graduation_year
- posting_date
- closing_date
- scraped_at
- updated_at
- application_url
- company_url
- job_type
- department
- industry

Also store:

raw_job_data

and:

normalized_job_data


==================================================
10. JOB DEDUPLICATION
==================================================

The same job may appear across multiple sources.

Implement deduplication using:

1. External job ID where available
2. Company + title + location
3. URL canonicalization
4. Description similarity
5. Fuzzy matching

Create:

JobDuplicateGroup

with:

- canonical_job_id
- duplicate_job_ids
- confidence
- reason

The UI should show:

"Found on 3 sources"

instead of showing three separate jobs.


==================================================
11. JOB SEARCH
==================================================

Allow natural-language searches such as:

"Find AI/ML/GenAI fresher jobs in Pune and Bangalore paying at least 8 LPA."

or:

"Find 2027 graduate SDE roles requiring Python."

Convert natural language into structured filters.

Filters:

- role
- location
- remote
- salary
- experience
- graduation year
- skills
- company
- source
- posted date
- employment type

Support saved searches.


==================================================
12. JOB ANALYSIS AGENT
==================================================

Create a JD Analysis Agent.

Input:
- job description

Output structured JSON:

{
    "role_type": [],
    "seniority": "",
    "required_skills": [],
    "preferred_skills": [],
    "required_experience": [],
    "education_requirements": [],
    "responsibilities": [],
    "nice_to_have": [],
    "technical_keywords": [],
    "soft_skills": [],
    "location_requirements": [],
    "salary_information": [],
    "graduation_requirements": [],
    "application_deadline": null
}

Use strict structured outputs.

Do not rely on free-form LLM output.


==================================================
13. CANDIDATE-JOB MATCHING
==================================================

Build a hybrid matching system.

Do NOT use only an LLM.

Use:

1. deterministic rule matching
2. keyword/skill matching
3. semantic similarity
4. LLM reasoning
5. weighted scoring

Example:

Technical skill match: 35%
Experience match: 20%
Role alignment: 15%
Education eligibility: 10%
Location: 5%
Salary: 10%
Career preference: 5%

Make weights configurable.

Output:

match_score: 0-100

Also output:

- strengths
- missing requirements
- concerns
- recommendation
- confidence

Recommendation:

- STRONG_APPLY
- APPLY
- MAYBE
- LOW_MATCH
- NOT_ELIGIBLE

Example:

Match: 89/100

Strong matches:
- Python
- RAG
- LLM agents
- FastAPI

Missing:
- AWS

Concern:
- JD requests 2 years experience

Recommendation:
STRONG_APPLY


==================================================
14. JOB RANKING
==================================================

Rank jobs based on:

- match score
- salary
- career preference
- company preference
- freshness
- location
- role relevance
- application difficulty
- previous application outcomes

The dashboard should show:

"Best jobs for you today"


==================================================
15. RESUME TAILORING AGENT
==================================================

The user has one MASTER RESUME.

For each job:

Input:
- master resume
- candidate profile
- job description

Output:

- tailored summary
- reordered skills
- reordered experience
- improved bullet wording
- relevant project ordering
- relevant keywords

Do NOT invent experience.

Allow:

- Generate tailored resume
- Preview
- Edit
- Approve
- Export PDF
- Export DOCX

Maintain versions:

ResumeVersion:
- id
- candidate_id
- job_id
- content
- created_at
- approved_at
- exported_at
- model
- prompt_version


==================================================
16. ATS ANALYZER
==================================================

Build an ATS analysis module.

Input:
- JD
- resume

Output:

- ATS score
- keyword match
- missing keywords
- section completeness
- formatting issues
- experience relevance
- skills relevance
- suggestions

Do NOT claim to perfectly reproduce a company's ATS.

Call it:

"Resume compatibility analysis"

rather than falsely claiming:

"Guaranteed ATS score."


==================================================
17. APPLICATION TRACKER
==================================================

Every job can have an application record.

Application:

- id
- job_id
- candidate_id
- status
- applied_at
- resume_version_id
- cover_letter
- application_url
- source
- referral_name
- referral_contact
- notes
- next_action
- next_action_date

Statuses:

SAVED
SHORTLISTED
RESUME_READY
APPLIED
OA
INTERVIEW
TECHNICAL_INTERVIEW
HR_INTERVIEW
OFFER
REJECTED
WITHDRAWN
ON_HOLD

Allow custom statuses later.


==================================================
18. APPLICATION PIPELINE UI
==================================================

Create a Kanban board:

Saved
→ Shortlisted
→ Resume Ready
→ Applied
→ OA
→ Interview
→ Offer

Rejected and Withdrawn should be separate.

Drag and drop should update status.


==================================================
19. INTERVIEW TRACKING
==================================================

Track:

- company
- role
- interview type
- date
- interviewer
- questions
- feedback
- result
- preparation notes

Interview types:

- HR
- Technical
- DSA
- System Design
- AI/ML
- Managerial
- Final

Allow interview preparation notes per job.


==================================================
20. REMINDERS
==================================================

Implement reminders:

- application follow-up
- OA deadline
- interview
- recruiter follow-up
- referral follow-up

Show:

"Today's actions"

Example:

3 applications need follow-up
1 OA deadline tomorrow
2 interviews this week


==================================================
21. DASHBOARD
==================================================

Build a polished dashboard.

Cards:

Jobs found today
Strong matches
Applications
OA
Interviews
Offers
Rejections
Response rate

Charts:

Applications over time
Applications by role
Applications by company
Applications by location
Match score distribution
Response rate
Interview conversion
Offer conversion

Also show:

TOP JOBS TODAY

Each card:

Company
Role
Location
Salary
Match score
Why match
Missing skills
Apply button
Save button
Tailor Resume button


==================================================
22. APPLICATION ANALYTICS
==================================================

Calculate:

Application response rate

OA conversion rate

Interview conversion rate

Offer conversion rate

Average time to response

Applications per week

Applications by role

Applications by location

Applications by source

Applications by company

Match score vs response rate

Skill gaps correlated with rejection

Example AI insight:

"Your AI/ML applications have a 14% interview conversion rate compared with 5% for generic SDE applications."

Do not make statistical claims when sample size is too small.

Show sample size.


==================================================
23. LEARNING FROM APPLICATION OUTCOMES
==================================================

Later implement a recommendation agent that learns from:

- applications
- interviews
- rejections
- offers
- job types
- match scores

Example:

"Jobs requiring Python + RAG + FastAPI have produced your highest response rate."

This should be based on actual tracked data.

Do not fabricate insights.

Use statistical confidence/sample-size warnings.


==================================================
24. AGENT ARCHITECTURE
==================================================

Use LangGraph.

Suggested graph:

START
  ↓
JobDiscovery
  ↓
Normalize
  ↓
Deduplicate
  ↓
AnalyzeJD
  ↓
MatchCandidate
  ↓
RankJobs
  ↓
HumanReview
  ↓
TailorResume
  ↓
ATSAnalysis
  ↓
HumanApproval
  ↓
ApplicationTracking
  ↓
Analytics

Do NOT create unnecessary agents.

Prefer deterministic code for deterministic tasks.

Use agents/LLMs only where reasoning adds value.


==================================================
25. HUMAN-IN-THE-LOOP
==================================================

The following actions MUST require explicit user confirmation:

- approving a tailored resume
- submitting an application
- sending an email
- contacting a recruiter
- changing candidate profile facts
- adding new verified experience

The system can recommend actions automatically but cannot silently execute them.


==================================================
26. UI REQUIREMENTS
==================================================

The UI should feel like a modern SaaS product.

Pages:

/dashboard
/jobs
/jobs/[id]
/saved
/applications
/applications/[id]
/interviews
/resumes
/resumes/[id]
/profile
/preferences
/analytics
/settings

Sidebar:

Dashboard
Discover Jobs
Saved Jobs
Applications
Interviews
Resumes
Analytics
Profile
Settings

Use:

- responsive design
- dark/light mode
- loading skeletons
- empty states
- error states
- toast notifications
- confirmation dialogs
- pagination
- filters
- sorting
- search


==================================================
27. JOB DETAILS PAGE
==================================================

Show:

Company
Role
Location
Salary
Experience
Source
Posted date

Match score

Why you match

Missing skills

JD analysis

Full JD

Application URL

Actions:

Save
Apply
Tailor Resume
Analyze Resume
Add Note
Change Status


==================================================
28. SECURITY
==================================================

Implement:

- authentication
- authorization
- input validation
- rate limiting
- secure password handling if passwords are used
- secure session handling
- CSRF protection where applicable
- SQL injection protection
- XSS protection
- safe file upload
- file type validation
- size limits
- secret management

Never expose:

- API keys
- database credentials
- internal prompts
- sensitive user data


==================================================
29. AI COST CONTROL
==================================================

Do not call an expensive LLM for every operation.

Use:

Deterministic code first.

Embeddings where appropriate.

Smaller/cheaper model for:

- classification
- extraction
- simple matching

Stronger model for:

- resume tailoring
- complex JD reasoning
- interview preparation

Cache:

- JD analysis
- embeddings
- job summaries
- resume analysis

Track:

- model
- tokens
- estimated cost
- latency

Create an AI usage dashboard for debugging.


==================================================
30. OBSERVABILITY
==================================================

Implement structured logging.

Track:

- request ID
- job source
- job ingestion
- agent execution
- model
- token usage
- latency
- errors
- retries

Create an agent execution log.

For every agent run:

Agent
Input
Output
Model
Duration
Token usage
Status
Error


==================================================
31. DATABASE
==================================================

Design normalized PostgreSQL schema.

At minimum:

users
candidate_profiles
education
experience
skills
projects
certifications
job_sources
jobs
job_duplicates
job_analysis
job_matches
saved_jobs
resumes
resume_versions
applications
application_events
interviews
reminders
notifications
saved_searches
agent_runs
ai_usage
audit_logs

Use UUIDs where appropriate.

Use timestamps consistently.

Create Alembic migrations.


==================================================
32. API DESIGN
==================================================

Create REST APIs.

Examples:

POST /auth/register
POST /auth/login
GET /profile
PUT /profile

GET /jobs
GET /jobs/{id}
POST /jobs/{id}/save

POST /jobs/search
POST /jobs/{id}/analyze
POST /jobs/{id}/match

POST /resumes/tailor
POST /resumes/analyze
GET /resumes
GET /resumes/{id}

POST /applications
GET /applications
PATCH /applications/{id}

POST /applications/{id}/events

GET /analytics

POST /searches
GET /searches

POST /reminders
GET /reminders


==================================================
33. BACKGROUND JOBS
==================================================

Use background jobs for:

- job discovery
- job ingestion
- deduplication
- JD analysis
- embedding generation
- match scoring
- resume analysis
- notifications

Do not make the main API request wait for long-running LLM workflows.


==================================================
34. ERROR HANDLING
==================================================

Implement:

- retries
- exponential backoff
- circuit breakers where appropriate
- dead-letter handling for failed jobs
- clear user-facing errors
- structured server logs

LLM failures must not crash the entire application.


==================================================
35. TESTING
==================================================

Write tests for:

Candidate profile
Job normalization
Deduplication
JD parsing
Matching
Resume safety
Application state transitions
API endpoints
Authentication
Permissions

Important test:

Given candidate profile:

Python = true
RAG = true

JD:

Python required
RAG required
AWS required

The system must NOT claim:

AWS experience = true

Another critical test:

If the LLM tries to add an unsupported skill to a resume, the system must reject it.


==================================================
36. SEED DATA
==================================================

Create development-only seed data.

Clearly label it as fake/demo data.

Never mix fake data with production data.

Provide:

scripts/seed.py


==================================================
37. ENVIRONMENT VARIABLES
==================================================

Create:

.env.example

Include:

DATABASE_URL
REDIS_URL
JWT_SECRET
ANTHROPIC_API_KEY
OPENAI_API_KEY
GOOGLE_API_KEY

Only the selected provider should be required.

Do not commit .env.


==================================================
38. DOCKER
==================================================

Create:

Dockerfile for frontend
Dockerfile for backend
Docker Compose

Services:

web
api
postgres
redis
worker

The entire application should start locally with:

docker compose up


==================================================
39. DOCUMENTATION
==================================================

Create:

README.md

docs/
    architecture.md
    database.md
    api.md
    agents.md
    job-sources.md
    resume-safety.md
    deployment.md
    development.md

README must contain:

- product overview
- architecture
- setup
- environment variables
- database setup
- running locally
- tests
- deployment
- limitations


==================================================
40. IMPLEMENTATION PHASES
==================================================

DO NOT build everything blindly in one step.

Implement in phases.

PHASE 0
Repository inspection
Architecture
Implementation plan
Database design

PHASE 1
Project setup
Docker
PostgreSQL
Redis
FastAPI
Next.js
Authentication
Basic UI

PHASE 2
Candidate profile
Master resume
Skills
Experience
Projects
Preferences

PHASE 3
Job database
Job source abstraction
Job ingestion
Normalization
Deduplication

PHASE 4
Job search
Filters
Saved searches
Job details

PHASE 5
JD Analysis Agent
Candidate matching
Job scoring
Ranking

PHASE 6
Resume tailoring
Resume versions
ATS compatibility analysis
PDF/DOCX export

PHASE 7
Application tracking
Kanban
Application events
Interviews
Reminders

PHASE 8
Analytics
Conversion metrics
Search analytics
Application insights

PHASE 9
Agent observability
AI usage
Cost tracking
Logging

PHASE 10
Testing
Security
Performance
Polishing
Documentation

After each phase:
- run tests
- run lint
- run type checks
- run build
- fix errors
- update documentation


==================================================
41. DEVELOPMENT PROCESS
==================================================

At the beginning:

1. Inspect the entire repository.
2. Identify existing files and architecture.
3. Do not overwrite useful existing code without reason.
4. Create:

docs/implementation-plan.md

Include:
- architecture
- components
- database schema
- APIs
- agent graph
- milestones
- risks
- assumptions

Then begin implementation.

After each milestone report:

- what was implemented
- files changed
- tests added
- tests passed
- remaining work
- known issues


==================================================
42. QUALITY REQUIREMENTS
==================================================

Code must be:

- readable
- modular
- typed
- testable
- documented
- maintainable

Avoid:

- giant files
- duplicated logic
- hardcoded configuration
- excessive abstractions
- unnecessary microservices
- unnecessary agents
- fake AI functionality
- placeholder buttons that don't work
- TODOs pretending to be completed functionality


==================================================
43. MVP PRIORITY
==================================================

If implementation becomes too large, prioritize:

P0:

1. Authentication
2. Candidate profile
3. Job ingestion
4. Job normalization
5. Deduplication
6. Job search
7. Job matching
8. Dashboard
9. Application tracking

P1:

10. JD analysis
11. Resume tailoring
12. ATS analysis
13. Resume export
14. Application analytics

P2:

15. Notifications
16. Advanced analytics
17. Learning from outcomes
18. Advanced agent observability


==================================================
44. IMPORTANT PRODUCT PRINCIPLES
==================================================

Principle 1:
The application must save the user time.

Principle 2:
AI should augment the user, not make uncontrolled decisions.

Principle 3:
Never fabricate candidate information.

Principle 4:
Human approval is required before submitting applications.

Principle 5:
Prefer deterministic software over LLMs when deterministic software is sufficient.

Principle 6:
Every important AI output should be inspectable.

Principle 7:
Every generated resume should be traceable to verified candidate information.

Principle 8:
Do not violate job-board terms or bypass anti-bot mechanisms.

Principle 9:
Design for production, even if initially deployed for one user.

Principle 10:
The application should be useful even if the AI provider is temporarily unavailable.


==================================================
45. FINAL EXPECTED RESULT
==================================================

At the end, I should be able to:

1. Create an account.
2. Enter my candidate profile.
3. Upload/create my master resume.
4. Define target roles.
5. Define locations.
6. Define minimum salary.
7. Run a job search.
8. Discover real jobs through permitted sources.
9. See deduplicated jobs.
10. See match scores.
11. Understand why each job matches me.
12. See missing skills.
13. Save jobs.
14. Generate a tailored resume.
15. Review the resume.
16. Export the resume.
17. Manually apply.
18. Mark the application as applied.
19. Track OA/interviews.
20. Track rejection/offer.
21. Set reminders.
22. View analytics.
23. Understand which jobs are producing the best results.

The application should be polished enough that I could demonstrate it in a technical interview as a serious AI engineering project.

==================================================
START NOW
==================================================

First inspect the repository.

DO NOT immediately start generating large amounts of code.

First:

1. Inspect repository structure.
2. Identify existing technologies.
3. Identify existing functionality.
4. Identify reusable components.
5. Identify potential conflicts.
6. Propose architecture.
7. Create docs/implementation-plan.md.
8. Create the initial database schema design.
9. Create the initial API design.
10. Create the initial LangGraph architecture.
11. Then begin Phase 1.

After Phase 1 is complete, run all relevant tests and checks before proceeding.

Continue implementing the project phase by phase until the complete MVP described above is functional.

Do not stop merely because the initial MVP works. Continue with testing, security, error handling, documentation, and polish.

If you encounter a blocker, explain the blocker, implement the best safe fallback, and continue with the rest of the project.