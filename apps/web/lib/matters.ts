import type { FocusSession, ProjectTile, Task } from './api-client.ts'
import type { Job } from './jobs.ts'
import { sessionTime } from './tasks.ts'

export type Matter = {
  href: string
  icon: 'focus' | 'jobs' | 'health'
  label: string
  value: string
  lit?: boolean
  alert?: boolean
}

/** The one thing worth a place beside her: what he's in, what she's on, what broke, or where to begin. */
export function matters({
  session,
  jobs,
  projects,
  tasks,
  now,
}: {
  session: FocusSession | null
  jobs: Job[]
  projects: ProjectTile[]
  tasks: Task[]
  now: Date
}): Matter | null {
  if (session)
    return {
      href: '/tasks',
      icon: 'focus',
      label: `${session.hardcore ? 'Locked in' : 'In focus'}, ${sessionTime(session, now)}`,
      value: session.tasks.map((t) => t.title).join(', ') || 'Done',
      lit: true,
    }
  const running = jobs.filter((j) => j.state === 'running')
  if (running.length)
    return {
      href: '/today',
      icon: 'jobs',
      label: running.length > 1 ? `She’s on ${running.length} jobs` : 'She’s working on',
      value: running[0].title,
      lit: true,
    }
  const broken = projects.find((p) => p.health === 'problem')
  if (broken)
    return {
      href: '/today',
      icon: 'health',
      label: 'Needs a look',
      value: `${broken.name}: ${broken.state}`,
      alert: true,
    }
  if (tasks.length)
    return { href: '/tasks', icon: 'focus', label: 'Start a focus session', value: tasks[0].title }
  return null
}
