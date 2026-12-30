/** How her orb is laid out on a screen that something reflects (docs/hardware.md#the-orb-as-a-hologram). */

export type Layout = 'plain' | 'glass' | 'pyramid'
/** Middle and size of a square, in percent of the largest square that fits the screen. */
export type Face = { left: number; top: number; size: number; transform: string }

export const LAYOUTS: { name: Layout; label: string }[] = [
  { name: 'plain', label: 'Just the screen' },
  { name: 'glass', label: 'One sheet of glass' },
  { name: 'pyramid', label: 'Pyramid' },
]

const SIDE = 34

export function faces(layout: Layout): Face[] {
  if (layout === 'plain') return [{ left: 50, top: 50, size: 100, transform: 'none' }]
  // Lying flat under glass at 45°, the reflection stands on its head.
  if (layout === 'glass') return [{ left: 50, top: 50, size: 100, transform: 'scaleY(-1)' }]
  // Each side of the pyramid reflects the picture next to it, whose top points outward.
  return [0, 90, 180, 270].map((turn) => {
    const angle = (turn * Math.PI) / 180
    const away = 50 - SIDE / 2
    return {
      left: 50 + Math.sin(angle) * away,
      top: 50 - Math.cos(angle) * away,
      size: SIDE,
      transform: `rotate(${turn}deg) scaleX(-1)`,
    }
  })
}

export const layoutFrom = (hash: string): Layout =>
  LAYOUTS.find(({ name }) => hash === `#${name}`)?.name ?? 'plain'
