import { TranscriptBook } from '@/components/transcript-book'

export default function TranscriptsPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Transcripts</h1>
        <p className="max-w-prose text-muted">
          THEA writes down what&rsquo;s said in the room and saves it on this PC with a summary. No
          audio is kept. Tell anyone else in the room before you start.
        </p>
      </div>
      <TranscriptBook />
    </section>
  )
}
