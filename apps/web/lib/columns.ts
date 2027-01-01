/** Which column each goes in: always the one that's shortest so far, so the columns end close together. */
export function deal(heights: number[], count: number): number[][] {
  const columns = Array.from({ length: Math.max(1, count) }, () => ({
    tall: 0,
    has: [] as number[],
  }))
  heights.forEach((height, i) => {
    const shortest = columns.reduce((best, c) => (c.tall < best.tall ? c : best))
    shortest.has.push(i)
    shortest.tall += height
  })
  return columns.map((c) => c.has)
}
