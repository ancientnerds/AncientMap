/** A cached empire must have the boundary the globe opens by default. */
export function hasBoundaryYears(metadata: unknown): metadata is { years: number[]; defaultYear: number } {
  if (!metadata || typeof metadata !== 'object' || !('years' in metadata) || !('defaultYear' in metadata)) return false
  const { years, defaultYear } = metadata
  return Array.isArray(years) && years.every(Number.isFinite) && years.includes(defaultYear)
}
