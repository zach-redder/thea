import Link from 'next/link'

import { SignInResult } from '@/components/connected-accounts'
import { PROVIDERS } from '@/lib/accounts'

export const dynamicParams = false

export function generateStaticParams() {
  return Object.keys(PROVIDERS).map((provider) => ({ provider }))
}

/** Where a provider sends the browser back after a sign-in. */
export default async function SignInPage({ params }: { params: Promise<{ provider: string }> }) {
  const { provider } = await params
  return (
    <section className="flex flex-col items-start gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">{PROVIDERS[provider]?.label}</h1>
      <SignInResult provider={provider} />
      <Link
        href="/settings#accounts"
        className="inline-flex min-h-11 items-center rounded-full border border-line px-5 text-sm font-semibold text-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
      >
        Back to Settings
      </Link>
    </section>
  )
}
