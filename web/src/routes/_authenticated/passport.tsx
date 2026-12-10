import { createFileRoute } from '@tanstack/react-router'
import { PassportPage } from '@/features/cbam/passport'

import { assessmentSearch } from '@/features/cbam/sectors/search'
import { AssessmentView } from '@/features/cbam/sectors/assessment-view'

export const Route = createFileRoute('/_authenticated/passport')({
  validateSearch: assessmentSearch,
  component: function Page() {
    const { assessment } = Route.useSearch()
    return assessment ? <AssessmentView id={assessment} to='/passport' /> : <PassportPage />
  },
})

