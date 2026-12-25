'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, ShieldCheck, Trash2 } from 'lucide-react'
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
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  ErrorState,
  Input,
  Label,
  Progress,
  Select,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
} from '@/components/ui'
import { api } from '@/lib/api'
import type { ProficiencyLevel } from '@/lib/types'
import { humanize, splitList } from '@/lib/utils'

const PROFICIENCIES: ProficiencyLevel[] = ['BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'EXPERT']

export default function ProfilePage() {
  const queryClient = useQueryClient()
  const profile = useQuery({ queryKey: ['profile'], queryFn: api.profile.get })
  const completeness = useQuery({
    queryKey: ['profile-completeness'],
    queryFn: api.profile.completeness,
  })

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['profile'] })
    void queryClient.invalidateQueries({ queryKey: ['profile-completeness'] })
    void queryClient.invalidateQueries({ queryKey: ['resume-master'] })
  }

  const [personal, setPersonal] = React.useState<Record<string, string>>({})
  const [skillName, setSkillName] = React.useState('')
  const [skillLevel, setSkillLevel] = React.useState<ProficiencyLevel>('INTERMEDIATE')

  const [educationOpen, setEducationOpen] = React.useState(false)
  const [experienceOpen, setExperienceOpen] = React.useState(false)
  const [projectOpen, setProjectOpen] = React.useState(false)

  const [educationForm, setEducationForm] = React.useState({
    degree: 'B.E.',
    branch: '',
    college: '',
    university: '',
    graduation_year: '',
    cgpa: '',
  })
  const [experienceForm, setExperienceForm] = React.useState({
    company: '',
    title: '',
    employment_type: 'INTERNSHIP',
    start_date: '',
    end_date: '',
    is_current: false,
    responsibilities: '',
    achievements: '',
    technologies: '',
  })
  const [projectForm, setProjectForm] = React.useState({
    name: '',
    description: '',
    technologies: '',
    responsibilities: '',
    outcomes: '',
    github_url: '',
    demo_url: '',
  })

  React.useEffect(() => {
    if (profile.data) {
      setPersonal({
        full_name: profile.data.full_name,
        email: profile.data.email,
        phone: profile.data.phone,
        location: profile.data.location,
        linkedin_url: profile.data.linkedin_url,
        github_url: profile.data.github_url,
        portfolio_url: profile.data.portfolio_url,
        headline: profile.data.headline,
        summary: profile.data.summary,
      })
    }
  }, [profile.data])

  const savePersonal = useMutation({
    mutationFn: () => api.profile.update(personal),
    onSuccess: () => {
      toast.success('Profile updated')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const addSkill = useMutation({
    mutationFn: () => api.profile.skills.add({ name: skillName, proficiency: skillLevel }),
    onSuccess: () => {
      setSkillName('')
      toast.success('Skill added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const removeSkill = useMutation({
    mutationFn: api.profile.skills.remove,
    onSuccess: invalidate,
  })

  const addEducation = useMutation({
    mutationFn: () =>
      api.profile.education.add({
        ...educationForm,
        graduation_year: educationForm.graduation_year
          ? Number(educationForm.graduation_year)
          : null,
        cgpa: educationForm.cgpa ? Number(educationForm.cgpa) : null,
      }),
    onSuccess: () => {
      setEducationOpen(false)
      toast.success('Education added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const addExperience = useMutation({
    mutationFn: () =>
      api.profile.experience.add({
        company: experienceForm.company,
        title: experienceForm.title,
        employment_type: experienceForm.employment_type as never,
        start_date: experienceForm.start_date || null,
        end_date: experienceForm.end_date || null,
        is_current: experienceForm.is_current,
        responsibilities: experienceForm.responsibilities
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
        achievements: experienceForm.achievements
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
        technologies: splitList(experienceForm.technologies),
      }),
    onSuccess: () => {
      setExperienceOpen(false)
      toast.success('Experience added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const addProject = useMutation({
    mutationFn: () =>
      api.profile.projects.add({
        name: projectForm.name,
        description: projectForm.description,
        technologies: splitList(projectForm.technologies),
        responsibilities: projectForm.responsibilities
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
        outcomes: projectForm.outcomes
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
        github_url: projectForm.github_url,
        demo_url: projectForm.demo_url,
      }),
    onSuccess: () => {
      setProjectOpen(false)
      toast.success('Project added')
      invalidate()
    },
    onError: (error: Error) => toast.error(error.message),
  })

  const removeExperience = useMutation({
    mutationFn: api.profile.experience.remove,
    onSuccess: invalidate,
  })
  const removeProject = useMutation({
    mutationFn: api.profile.projects.remove,
    onSuccess: invalidate,
  })
  const removeEducation = useMutation({
    mutationFn: api.profile.education.remove,
    onSuccess: invalidate,
  })

  if (profile.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-1/3" />
        <Skeleton className="h-64" />
      </div>
    )
  }

  if (profile.isError || !profile.data) {
    return (
      <ErrorState message={(profile.error as Error)?.message} onRetry={() => void profile.refetch()} />
    )
  }

  const data = profile.data

  return (
    <>
      <PageHeader
        title="Candidate profile"
        description="This is the single source of truth for every resume JobPilot generates. Nothing appears on a resume unless it exists here."
        actions={
          <Link href="/preferences">
            <Button variant="outline">Job preferences</Button>
          </Link>
        }
      />

      {completeness.data && (
        <Card className="mb-6">
          <CardContent className="pt-5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex-1">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-success" />
                  <p className="font-medium">Profile {completeness.data.score}% complete</p>
                </div>
                <Progress value={completeness.data.score} className="mt-2 max-w-md" />
                {completeness.data.missing.length > 0 && (
                  <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    {completeness.data.missing.map((item) => (
                      <li key={item}>• {item}</li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="flex gap-2">
                <Badge variant={completeness.data.ready_for_matching ? 'success' : 'muted'}>
                  {completeness.data.ready_for_matching ? 'Ready to match' : 'Matching limited'}
                </Badge>
                <Badge variant={completeness.data.ready_for_tailoring ? 'success' : 'muted'}>
                  {completeness.data.ready_for_tailoring ? 'Ready to tailor' : 'Tailoring limited'}
                </Badge>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      <Tabs defaultValue="personal">
        <TabsList className="flex-wrap">
          <TabsTrigger value="personal">Personal</TabsTrigger>
          <TabsTrigger value="education">Education</TabsTrigger>
          <TabsTrigger value="experience">Experience</TabsTrigger>
          <TabsTrigger value="skills">Skills</TabsTrigger>
          <TabsTrigger value="projects">Projects</TabsTrigger>
        </TabsList>

        <TabsContent value="personal">
          <Card>
            <CardContent className="space-y-4 pt-5">
              <div className="grid gap-4 sm:grid-cols-2">
                {[
                  ['full_name', 'Full name'],
                  ['email', 'Email'],
                  ['phone', 'Phone'],
                  ['location', 'Location'],
                  ['linkedin_url', 'LinkedIn URL'],
                  ['github_url', 'GitHub URL'],
                  ['portfolio_url', 'Portfolio URL'],
                  ['headline', 'Headline'],
                ].map(([field, label]) => (
                  <div key={field} className="space-y-1.5">
                    <Label htmlFor={field}>{label}</Label>
                    <Input
                      id={field}
                      value={personal[field] ?? ''}
                      onChange={(event) =>
                        setPersonal((current) => ({ ...current, [field]: event.target.value }))
                      }
                    />
                  </div>
                ))}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="summary">Professional summary</Label>
                <Textarea
                  id="summary"
                  rows={4}
                  value={personal.summary ?? ''}
                  onChange={(event) =>
                    setPersonal((current) => ({ ...current, summary: event.target.value }))
                  }
                  placeholder="Final-year Computer Engineering student building RAG systems with Python and FastAPI…"
                />
              </div>

              <Button onClick={() => savePersonal.mutate()} loading={savePersonal.isPending}>
                Save changes
              </Button>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="education">
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-base">Education</CardTitle>
              <Button size="sm" onClick={() => setEducationOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              {data.educations.length === 0 && (
                <p className="text-sm text-muted-foreground">No education added yet.</p>
              )}
              {data.educations.map((education) => (
                <div key={education.id} className="flex items-start justify-between rounded-md border p-3">
                  <div>
                    <p className="font-medium">
                      {education.degree} {education.branch}
                    </p>
                    <p className="text-sm text-muted-foreground">
                      {education.college} {education.university && `· ${education.university}`}
                    </p>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {education.graduation_year && `Graduating ${education.graduation_year}`}
                      {education.cgpa && ` · CGPA ${education.cgpa}/${education.cgpa_scale}`}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => removeEducation.mutate(education.id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="experience">
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <div>
                <CardTitle className="text-base">Verified experience</CardTitle>
                <p className="mt-1 text-xs text-muted-foreground">
                  Write each responsibility on its own line — these become your resume bullets.
                </p>
              </div>
              <Button size="sm" onClick={() => setExperienceOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              {data.experiences.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  No experience added. Internships and freelance work count.
                </p>
              )}
              {data.experiences.map((experience) => (
                <div key={experience.id} className="rounded-md border p-3">
                  <div className="flex items-start justify-between">
                    <div>
                      <p className="font-medium">
                        {experience.title} — {experience.company}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {humanize(experience.employment_type)}
                        {experience.start_date && ` · ${experience.start_date}`}
                        {experience.end_date && ` – ${experience.end_date}`}
                        {experience.is_current && ' – Present'}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => removeExperience.mutate(experience.id)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                  <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-foreground/90">
                    {experience.responsibilities.map((item, index) => (
                      <li key={index}>{item}</li>
                    ))}
                    {experience.achievements.map((item, index) => (
                      <li key={`a-${index}`}>{item}</li>
                    ))}
                  </ul>
                  {experience.technologies.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {experience.technologies.map((tech) => (
                        <Badge key={tech} variant="muted">
                          {tech}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="skills">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Verified skills</CardTitle>
              <p className="text-xs text-muted-foreground">
                Only skills listed here can ever appear on a generated resume.
              </p>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap gap-2">
                <Input
                  className="w-48"
                  value={skillName}
                  onChange={(event) => setSkillName(event.target.value)}
                  placeholder="e.g. Python"
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && skillName.trim()) addSkill.mutate()
                  }}
                />
                <Select
                  className="w-40"
                  value={skillLevel}
                  onChange={(event) => setSkillLevel(event.target.value as ProficiencyLevel)}
                >
                  {PROFICIENCIES.map((level) => (
                    <option key={level} value={level}>
                      {humanize(level)}
                    </option>
                  ))}
                </Select>
                <Button
                  disabled={!skillName.trim()}
                  loading={addSkill.isPending}
                  onClick={() => addSkill.mutate()}
                >
                  <Plus className="h-3.5 w-3.5" /> Add skill
                </Button>
              </div>

              <div className="flex flex-wrap gap-2">
                {data.skills.length === 0 && (
                  <p className="text-sm text-muted-foreground">No skills added yet.</p>
                )}
                {data.skills.map((skill) => (
                  <span
                    key={skill.id}
                    className="group inline-flex items-center gap-1.5 rounded-full border bg-secondary px-3 py-1 text-sm"
                  >
                    {skill.name}
                    <span className="text-[10px] text-muted-foreground">
                      {humanize(skill.proficiency)}
                    </span>
                    <button
                      className="opacity-0 transition-opacity group-hover:opacity-100"
                      onClick={() => removeSkill.mutate(skill.id)}
                      aria-label={`Remove ${skill.name}`}
                    >
                      <Trash2 className="h-3 w-3 text-muted-foreground hover:text-destructive" />
                    </button>
                  </span>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="projects">
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-base">Projects</CardTitle>
              <Button size="sm" onClick={() => setProjectOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              {data.projects.length === 0 && (
                <p className="text-sm text-muted-foreground">No projects added yet.</p>
              )}
              {data.projects.map((project) => (
                <div key={project.id} className="rounded-md border p-3">
                  <div className="flex items-start justify-between">
                    <div>
                      <p className="font-medium">{project.name}</p>
                      <p className="text-sm text-muted-foreground">{project.description}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => removeProject.mutate(project.id)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                  <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-foreground/90">
                    {[...project.responsibilities, ...project.outcomes].map((item, index) => (
                      <li key={index}>{item}</li>
                    ))}
                  </ul>
                  {project.technologies.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {project.technologies.map((tech) => (
                        <Badge key={tech} variant="muted">
                          {tech}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* --- dialogs --- */}
      <Dialog open={educationOpen} onOpenChange={setEducationOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add education</DialogTitle>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            {[
              ['degree', 'Degree'],
              ['branch', 'Branch'],
              ['college', 'College'],
              ['university', 'University'],
              ['graduation_year', 'Graduation year'],
              ['cgpa', 'CGPA'],
            ].map(([field, label]) => (
              <div key={field} className="space-y-1.5">
                <Label htmlFor={`edu-${field}`}>{label}</Label>
                <Input
                  id={`edu-${field}`}
                  value={(educationForm as Record<string, string>)[field] ?? ''}
                  onChange={(event) =>
                    setEducationForm((form) => ({ ...form, [field]: event.target.value }))
                  }
                />
              </div>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEducationOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => addEducation.mutate()} loading={addEducation.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={experienceOpen} onOpenChange={setExperienceOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Add experience</DialogTitle>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="exp-company">Company</Label>
              <Input
                id="exp-company"
                value={experienceForm.company}
                onChange={(event) =>
                  setExperienceForm((form) => ({ ...form, company: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="exp-title">Title</Label>
              <Input
                id="exp-title"
                value={experienceForm.title}
                onChange={(event) =>
                  setExperienceForm((form) => ({ ...form, title: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="exp-type">Type</Label>
              <Select
                id="exp-type"
                value={experienceForm.employment_type}
                onChange={(event) =>
                  setExperienceForm((form) => ({ ...form, employment_type: event.target.value }))
                }
              >
                {['INTERNSHIP', 'FULL_TIME', 'PART_TIME', 'CONTRACT'].map((type) => (
                  <option key={type} value={type}>
                    {humanize(type)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1.5">
                <Label htmlFor="exp-start">Start</Label>
                <Input
                  id="exp-start"
                  type="date"
                  value={experienceForm.start_date}
                  onChange={(event) =>
                    setExperienceForm((form) => ({ ...form, start_date: event.target.value }))
                  }
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="exp-end">End</Label>
                <Input
                  id="exp-end"
                  type="date"
                  value={experienceForm.end_date}
                  onChange={(event) =>
                    setExperienceForm((form) => ({ ...form, end_date: event.target.value }))
                  }
                />
              </div>
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="exp-resp">Responsibilities (one per line)</Label>
            <Textarea
              id="exp-resp"
              rows={4}
              value={experienceForm.responsibilities}
              onChange={(event) =>
                setExperienceForm((form) => ({ ...form, responsibilities: event.target.value }))
              }
              placeholder={'Built a retrieval augmented generation pipeline using Python and FastAPI\nDesigned PostgreSQL schemas for document storage'}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="exp-tech">Technologies (comma separated)</Label>
            <Input
              id="exp-tech"
              value={experienceForm.technologies}
              onChange={(event) =>
                setExperienceForm((form) => ({ ...form, technologies: event.target.value }))
              }
              placeholder="Python, FastAPI, PostgreSQL"
            />
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setExperienceOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => addExperience.mutate()} loading={addExperience.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={projectOpen} onOpenChange={setProjectOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Add project</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="proj-name">Name</Label>
              <Input
                id="proj-name"
                value={projectForm.name}
                onChange={(event) =>
                  setProjectForm((form) => ({ ...form, name: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="proj-desc">Description</Label>
              <Textarea
                id="proj-desc"
                value={projectForm.description}
                onChange={(event) =>
                  setProjectForm((form) => ({ ...form, description: event.target.value }))
                }
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="proj-resp">What you did (one per line)</Label>
              <Textarea
                id="proj-resp"
                rows={3}
                value={projectForm.responsibilities}
                onChange={(event) =>
                  setProjectForm((form) => ({ ...form, responsibilities: event.target.value }))
                }
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="proj-tech">Technologies</Label>
                <Input
                  id="proj-tech"
                  value={projectForm.technologies}
                  onChange={(event) =>
                    setProjectForm((form) => ({ ...form, technologies: event.target.value }))
                  }
                  placeholder="Python, LangGraph"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="proj-github">GitHub URL</Label>
                <Input
                  id="proj-github"
                  value={projectForm.github_url}
                  onChange={(event) =>
                    setProjectForm((form) => ({ ...form, github_url: event.target.value }))
                  }
                />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setProjectOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => addProject.mutate()} loading={addProject.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
