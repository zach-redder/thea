import type { Metadata } from 'next'

import { Hologram } from '@/components/hologram/hologram'

import './hologram.css'

export const metadata: Metadata = { title: 'THEA' }

/** The see-through layer over the PC's screens (docs/desktop.md#the-hologram). */
export default function HologramPage() {
  return <Hologram />
}
