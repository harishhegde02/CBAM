import { createFileRoute } from '@tanstack/react-router'
import { SupplyChainRiskMapPage } from '@/features/cbam/supply-chain'

import { assessmentSearch } from '@/features/cbam/sectors/search'
import { AssessmentView } from '@/features/cbam/sectors/assessment-view'

export const Route = createFileRoute('/_authenticated/supply-chain')({
  validateSearch: assessmentSearch,
  component: function Page() {
    const { assessment } = Route.useSearch()
    return assessment ? <AssessmentView id={assessment} to='/supply-chain' /> : <SupplyChainRiskMapPage />
  },
})
