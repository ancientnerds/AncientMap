// Both arms of the sweep cross a point at the same angle modulo 180°.
export function sweepIndex(items: { id: string; lon: number | null }[]) {
  return items.flatMap(({ id, lon }) => lon == null ? [] : [{ id, angle: (lon + 180) % 180 }])
    .sort((a, b) => a.angle - b.angle)
}

export function sweptIds(index: ReturnType<typeof sweepIndex>, from: number, to: number) {
  const ids: string[] = []
  function collect(start: number, end: number) {
    let lo = 0
    let hi = index.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (index[mid].angle < start) lo = mid + 1
      else hi = mid
    }
    for (let i = lo; i < index.length && index[i].angle < end; i++) ids.push(index[i].id)
  }
  if (to - from >= 180) return index.map(point => point.id)
  if (from % 180 > to % 180) {
    collect(from % 180, 180)
    collect(0, to % 180)
  } else collect(from % 180, to % 180)
  return ids
}

export function shouldSweep(enabled: boolean, reduced: boolean, hidden: boolean, inView: boolean) {
  return enabled && !reduced && !hidden && inView
}
