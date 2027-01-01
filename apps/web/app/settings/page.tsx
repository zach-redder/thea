import { SettingsBoard } from '@/components/settings-board'

export default function SettingsPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">Settings</h1>
      <SettingsBoard />
    </section>
  )
}
