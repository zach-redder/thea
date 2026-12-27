import type { Metadata } from 'next'

import { Projection } from '@/components/projection'

export const metadata: Metadata = { title: 'THEA' }

/** Only her, on black: for a tablet or a spare screen under glass, where the black disappears. */
export default function OrbPage() {
  return <Projection />
}
