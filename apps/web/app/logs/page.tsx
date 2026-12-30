import { SessionLog } from '@/components/session-log'

export default function LogsPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Logs</h1>
        <p className="max-w-prose text-muted">
          Recent conversations, newest first. Tool calls and proactive actions join them later.
        </p>
      </div>
      <SessionLog />
    </section>
  )
}
