export function assessmentSearch(search: Record<string, unknown>): { assessment?: number } {
  if (search.assessment == null) return {}
  const id = Number(search.assessment)
  if (!Number.isSafeInteger(id) || id < 1) throw new Error('Enter a positive assessment number.')
  return { assessment: id }
}
