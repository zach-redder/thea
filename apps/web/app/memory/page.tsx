import { MemoryBrowser } from '@/components/memory-browser'

export default function MemoryPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Memory</h1>
        <p className="max-w-prose text-muted">
          What THEA knows by heart and uses when you talk. Add something yourself, correct
          what&rsquo;s wrong, or have her forget it.
        </p>
      </div>
      <MemoryBrowser />
    </section>
  )
}
