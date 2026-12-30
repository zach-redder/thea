import { MemoryBrowser } from '@/components/memory-browser'

export default function MemoryPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Memory</h1>
        <p className="max-w-prose text-muted">
          What THEA has kept from your conversations. Add something yourself, correct what&rsquo;s
          wrong, or have her forget it. A brighter point means it matters more.
        </p>
      </div>
      <MemoryBrowser />
    </section>
  )
}
