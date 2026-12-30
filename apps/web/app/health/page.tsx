import { HealthBoard } from '@/components/health-board'
import { SpeedLog } from '@/components/speed-log'

export default function HealthPage() {
  return (
    <section className="flex flex-col gap-8 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">Health</h1>
      <HealthBoard />
      <SpeedLog />
    </section>
  )
}
