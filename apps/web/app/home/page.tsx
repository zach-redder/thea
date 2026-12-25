import { HouseBoard } from '@/components/house-board'

export default function HomePage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">Home</h1>
      <HouseBoard />
    </section>
  )
}
