import { createFileRoute } from '@tanstack/react-router'
import { SupplyChainRiskMapPage } from '@/features/cbam/supply-chain'

export const Route = createFileRoute('/_authenticated/supply-chain')({
  component: SupplyChainRiskMapPage,
})
