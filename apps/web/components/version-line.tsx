'use client'

import { theaApi } from '@/lib/api-client'
import { useLoaded } from '@/lib/use-loaded'

/** Which THEA is running, as she says herself. */
export function VersionLine() {
  const { data } = useLoaded(theaApi.health)
  if (!data) return null
  return <p className="text-sm text-muted">THEA {data.version}</p>
}
