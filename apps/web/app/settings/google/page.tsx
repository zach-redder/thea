import Link from 'next/link'

import { GoogleSignInResult } from '@/components/connected-accounts'

export default function GoogleSignInPage() {
  return (
    <section className="flex flex-col items-start gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">Google</h1>
      <GoogleSignInResult />
      <Link
        href="/settings"
        className="inline-flex min-h-11 items-center rounded-full border border-line px-5 text-sm font-semibold text-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
      >
        Back to Settings
      </Link>
    </section>
  )
}
