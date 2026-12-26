'use client'

import { useEffect, useState } from 'react'

import { SAYING_EVENT, told } from '@/lib/telling'

const DONE_MS = 9_000 // after the last thing she said about it

/** Which rows she has got to while talking, and which she's at. Nothing while she talks about something else. */
export function useTold(rows: string[]): (index: number) => 'now' | 'told' | 'waiting' | undefined {
  const [so, setSo] = useState<{ far: number[]; now: number[] }>({ far: [], now: [] })
  const all = rows.join('\n')
  useEffect(() => {
    let over: ReturnType<typeof setTimeout> | undefined
    const hear = (event: Event) => {
      const sentence = (event as CustomEvent<string>).detail
      const now = all.split('\n').flatMap((row, i) => (told(row, sentence) ? [i] : []))
      if (now.length === 0) return
      clearTimeout(over)
      over = setTimeout(() => setSo({ far: [], now: [] }), DONE_MS)
      setSo((before) => ({ far: [...new Set([...before.far, ...now])], now }))
    }
    window.addEventListener(SAYING_EVENT, hear)
    return () => {
      clearTimeout(over)
      window.removeEventListener(SAYING_EVENT, hear)
    }
  }, [all])
  return (index) =>
    so.far.length === 0
      ? undefined
      : so.now.includes(index)
        ? 'now'
        : so.far.includes(index)
          ? 'told'
          : 'waiting'
}
