'use client'

import { useEffect } from 'react'

import { conversation } from '@/lib/conversation'
import { useApiToken } from '@/lib/use-api-token'

/** Keeps every page in step with her, wherever the talking happens. */
export function LiveLink() {
  const token = useApiToken()
  useEffect(() => {
    if (!token) return
    conversation.load(token)
    return conversation.follow()
  }, [token])
  return null
}
