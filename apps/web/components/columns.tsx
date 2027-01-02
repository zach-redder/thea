'use client'

import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'

import { deal } from '@/lib/columns'

/**
 * Cards under each other in as many columns as fit. Each column is a stack of its own, so a tall card leaves no
 * gap beside it. `tall` is roughly how tall each is, to even the columns out; where a card goes is settled once,
 * so nothing jumps to another column while it's being edited.
 */
export function Columns({
  items,
  width = 416,
  most = 3,
}: {
  items: { key: string; tall: number; card: ReactNode }[]
  /** The narrowest a column may be, in pixels. */
  width?: number
  most?: number
}) {
  const box = useRef<HTMLDivElement>(null)
  const [count, setCount] = useState(1)
  const keys = items.map((i) => i.key).join()
  const settle = (columns: number) => ({
    count: columns,
    keys,
    dealt: deal(
      items.map((i) => i.tall),
      columns,
    ),
  })
  const [places, setPlaces] = useState(() => settle(1))
  if (places.count !== count || places.keys !== keys) setPlaces(settle(count))

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    const fit = () =>
      setCount(Math.max(1, Math.min(most, items.length, Math.floor(el.clientWidth / width))))
    fit()
    const watch = new ResizeObserver(fit)
    watch.observe(el)
    return () => watch.disconnect()
  }, [items.length, most, width])

  return (
    <div ref={box} className="flex items-start gap-5">
      {places.dealt.map((column, n) => (
        <div key={n} className="flex min-w-0 flex-1 flex-col gap-5">
          {column.map(
            (i) =>
              items[i] && (
                // One that has nothing to show leaves no gap behind.
                <div key={items[i].key} className="empty:hidden">
                  {items[i].card}
                </div>
              ),
          )}
        </div>
      ))}
    </div>
  )
}
