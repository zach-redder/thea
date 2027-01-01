'use client'

import { useEffect, useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react'

const GAP = 8
const EDGE = 12
const LEAST = 176 // pixels worth opening into; with less it goes where there's more

/**
 * What opens out of a control. In the browser's top layer, so no card or scrolling list cuts it off.
 * The control decides when it's open and keeps the focus.
 */
export function Popup({
  anchor,
  onClose,
  className = '',
  children,
}: {
  anchor: RefObject<HTMLElement | null>
  onClose: () => void
  className?: string
  children: ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  })

  useLayoutEffect(() => {
    const [el, from] = [box.current, anchor.current]
    if (!el || !from) return
    el.showPopover()
    const place = () => {
      const at = from.getBoundingClientRect()
      const [below, above] = [window.innerHeight - at.bottom, at.top]
      const up = below < Math.min(el.scrollHeight + GAP + EDGE, LEAST) && above > below
      el.style.minWidth = `${at.width}px`
      el.style.maxHeight = `${(up ? above : below) - GAP - EDGE}px`
      // Towards the middle of the page, so it doesn't stick out of the card at the edge.
      const right =
        at.right > window.innerWidth / 2 && at.left + at.width / 2 > window.innerWidth / 2
      const left = Math.min(
        right ? at.right - el.offsetWidth : at.left,
        window.innerWidth - el.offsetWidth - EDGE,
      )
      el.style.left = `${Math.max(EDGE, left)}px`
      el.style.top = up ? 'auto' : `${at.bottom + GAP}px`
      el.style.bottom = up ? `${window.innerHeight - at.top + GAP}px` : 'auto'
      el.dataset.up = String(up)
    }
    place()
    const outside = (e: PointerEvent) => {
      const to = e.target as Node
      if (!el.contains(to) && !from.contains(to)) close.current()
    }
    document.addEventListener('pointerdown', outside, true)
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [anchor])

  return (
    <div ref={box} popover="manual" className={`popup ${className}`}>
      {children}
    </div>
  )
}
