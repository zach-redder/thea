import { AboutBoard } from '@/components/about-board'

export default function AboutPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">About you</h1>
        <p className="max-w-prose text-muted">
          What THEA knows about your life. Fill in what you like, or just tell her: she writes it
          down here.
        </p>
      </div>
      <AboutBoard />
    </section>
  )
}
