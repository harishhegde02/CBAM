import { createFileRoute } from '@tanstack/react-router'
import { SectorPage } from '@/features/cbam/sectors'

export const Route = createFileRoute('/_authenticated/sectors')({
  validateSearch(search: Record<string, unknown>): { revise?: number } {
    const id = Number(search.revise)
    return Number.isSafeInteger(id) && id > 0 ? { revise: id } : {}
  },
  component: function Page() {
    const { revise } = Route.useSearch()
    return <SectorPage key={revise ?? 'new'} revise={revise} />
  },
})
