import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Factory,
  Flame,
  Layers,
  Loader2,
  PackageCheck,
  ShieldAlert,
  Sparkles,
  Zap,
} from 'lucide-react'
import {
  ApiError,
  getInsights,
  type Gap,
  type Insights,
  type WorkspaceState,
} from '@/lib/cbam-api'
import { cn } from '@/lib/utils'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Main } from '@/components/layout/main'
import { CbamTopBar } from '../components/cbam-top-bar'
import { AssessmentPicker, SectorMapPreview } from '../sectors/assessment-view'
import { PageHeader } from '../components/page-header'
import { fmt } from '../insights/format'
import { useServerWorkspace } from '../lib/use-server-workspace'
import {
  StageEmissionsChart,
  StageRiskIndexChart,
  type RiskLevel,
  type StageNode,
} from './charts'

const RISK_BADGE_STYLE: Record<RiskLevel, string> = {
  EXTREME:
    'border-red-500/40 bg-red-500/15 text-red-700 dark:text-red-300',
  HIGH:
    'border-orange-500/40 bg-orange-500/15 text-orange-700 dark:text-orange-300',
  MEDIUM:
    'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300',
  LOW:
    'border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
}

const RISK_RING_STYLE: Record<RiskLevel, string> = {
  EXTREME: 'border-red-500/50 bg-red-500/5',
  HIGH: 'border-orange-500/50 bg-orange-500/5',
  MEDIUM: 'border-amber-500/40 bg-amber-500/5',
  LOW: 'border-emerald-500/40 bg-emerald-500/5',
}

function classifyRisk(score: number): RiskLevel {
  if (score >= 75) return 'EXTREME'
  if (score >= 55) return 'HIGH'
  if (score >= 30) return 'MEDIUM'
  return 'LOW'
}

function countMatchingGaps(gaps: Gap[], keywords: string[]): number {
  return gaps.filter(
    (g) =>
      g.status === 'open' &&
      keywords.some((kw) => g.input_key.toLowerCase().includes(kw))
  ).length
}

/**
 * Maps live Insights + WorkspaceState into the 5-stage fastener factory flow:
 * 1. Wire Rod -> 2. Forging -> 3. Heat Treatment -> 4. Coating -> 5. Export
 */
function buildLiveStages(
  insights: Insights,
  ws: WorkspaceState | null
): StageNode[] {
  const items = insights.breakdown.items
  const total = Math.max(insights.breakdown.total_tco2, 0.0001)
  const gaps = ws?.gaps ?? []

  const precursorItems = items.filter((i) => i.category === 'precursor')
  const electricityItems = items.filter((i) => i.category === 'electricity')
  const fuelItems = items.filter((i) => i.category === 'fuel')
  const processItems = items.filter((i) => i.category === 'process')

  const precursorTco2 = precursorItems.reduce((s, i) => s + i.tco2, 0)
  const elecTotal = electricityItems.reduce((s, i) => s + i.tco2, 0)
  const fuelTotal = fuelItems.reduce((s, i) => s + i.tco2, 0)
  const processTotal = processItems.reduce((s, i) => s + i.tco2, 0)

  // Fastener plant allocation across in-house stages:
  // Forging uses ~65% of electricity; Coating/Finishing uses ~35% electricity + process finishing;
  // Heat Treatment uses thermal fuels + process combustion.
  const forgingTco2 = elecTotal * 0.65
  const heatTco2 = fuelTotal + processTotal * 0.75
  const coatingTco2 = elecTotal * 0.35 + processTotal * 0.25
  const exportTco2 = 0 // Logistics / compliance gate (no direct manufacturing tCO2)

  // Stage 1: Wire Rod (Upstream Precursor)
  const wireGaps = countMatchingGaps(gaps, ['precursor', 'wire', 'see'])
  const wireFallback = precursorItems.some((i) => i.fallback_based)
  const wireShare = (precursorTco2 / total) * 100
  const wireScore = Math.min(
    98,
    Math.round(wireShare * 0.9 + wireGaps * 25 + (wireFallback ? 22 : 12))
  )

  // Stage 2: Forging
  const forgingGaps = countMatchingGaps(gaps, ['elec', 'grid', 'production'])
  const forgingFallback = electricityItems.some((i) => i.fallback_based)
  const forgingShare = (forgingTco2 / total) * 100
  const forgingScore = Math.min(
    95,
    Math.round(forgingShare * 1.1 + forgingGaps * 22 + (forgingFallback ? 18 : 8))
  )

  // Stage 3: Heat Treatment
  const heatGaps = countMatchingGaps(gaps, ['fuel', 'furnace', 'gas', 'diesel', 'lpg', 'process'])
  const heatFallback =
    fuelItems.some((i) => i.fallback_based) ||
    processItems.some((i) => i.fallback_based)
  const heatShare = (heatTco2 / total) * 100
  const heatScore = Math.min(
    95,
    Math.round(heatShare * 1.15 + heatGaps * 22 + (heatFallback ? 18 : 10))
  )

  // Stage 4: Coating
  const coatingGaps = countMatchingGaps(gaps, ['coating', 'process', 'elec'])
  const coatingShare = (coatingTco2 / total) * 100
  const coatingScore = Math.min(
    90,
    Math.round(coatingShare * 1.2 + coatingGaps * 18 + (forgingFallback ? 12 : 6))
  )

  // Stage 5: Export & EU CBAM Verification Gate
  const openErrors = ws?.open_errors ?? 0
  const openGaps = ws?.open_gaps ?? 0
  const status = ws?.passport?.status ?? 'Draft'
  const dq = insights.baseline.data_quality_label
  const statusPenalty =
    status === 'Externally Verified'
      ? 5
      : status === 'Expert-Reviewed'
        ? 18
        : status === 'User-Confirmed'
          ? 30
          : 45
  const dqPenalty = dq === 'C' ? 25 : dq === 'B' ? 12 : 0
  const exportScore = Math.min(
    95,
    statusPenalty + dqPenalty + openErrors * 15 + openGaps * 12
  )

  return [
    {
      id: 'wire-rod',
      step: 1,
      name: 'Wire Rod (Precursor)',
      shortName: 'Wire Rod',
      subtitle: 'Upstream steel mill SEE & supplier data',
      categoryLabel: 'Scope 3 Precursor',
      tco2: precursorTco2,
      sharePct: wireShare,
      riskLevel: classifyRisk(wireScore),
      riskScore: wireScore,
      openGaps: wireGaps,
      fallbackUsed: wireFallback,
      drivers:
        precursorItems.length > 0
          ? precursorItems.map((i) => `${i.label}: ${fmt(i.tco2, 1)} tCO₂`)
          : ['Wire rod embedded emissions (SEE)'],
      bottleneck:
        wireGaps > 0
          ? 'Missing verified supplier SEE blocks CBAM calculation.'
          : wireFallback
            ? 'Using fallback precursor factor (widens uncertainty band).'
            : 'Precursor emissions represent the largest embedded carbon share.',
      actionLabel: 'Review precursor inputs',
      actionTo: '/allocation',
    },
    {
      id: 'forging',
      step: 2,
      name: 'Cold / Hot Forging',
      shortName: 'Forging',
      subtitle: 'Headers, presses & grid electricity draw',
      categoryLabel: 'Scope 2 Electricity',
      tco2: forgingTco2,
      sharePct: forgingShare,
      riskLevel: classifyRisk(forgingScore),
      riskScore: forgingScore,
      openGaps: forgingGaps,
      fallbackUsed: forgingFallback,
      drivers:
        electricityItems.length > 0
          ? electricityItems.map((i) => `${i.label} (~65%): ${fmt(i.tco2 * 0.65, 1)} tCO₂`)
          : ['Grid electricity (CEA v19: 0.716 tCO₂/MWh)'],
      bottleneck:
        forgingGaps > 0
          ? 'Electricity bill or production allocation gap open.'
          : 'High Indian grid emission factor drives indirect emissions.',
      actionLabel: 'Simulate renewable PPA',
      actionTo: '/insights',
    },
    {
      id: 'heat-treatment',
      step: 3,
      name: 'Heat Treatment',
      shortName: 'Heat Treat',
      subtitle: 'Annealing / hardening furnaces & fuels',
      categoryLabel: 'Scope 1 Fuel + Process',
      tco2: heatTco2,
      sharePct: heatShare,
      riskLevel: classifyRisk(heatScore),
      riskScore: heatScore,
      openGaps: heatGaps,
      fallbackUsed: heatFallback,
      drivers:
        fuelItems.length + processItems.length > 0
          ? [
              ...fuelItems.map((i) => `${i.label}: ${fmt(i.tco2, 1)} tCO₂`),
              ...processItems.map((i) => `${i.label}: ${fmt(i.tco2 * 0.75, 1)} tCO₂`),
            ]
          : ['Furnace oil / natural gas combustion'],
      bottleneck:
        heatGaps > 0
          ? 'Missing fuel invoice, NCV, or oxidation factor verification.'
          : 'Heavy fossil fuel use in furnaces creates direct Scope 1 exposure.',
      actionLabel: 'Test fuel switch',
      actionTo: '/insights',
    },
    {
      id: 'coating',
      step: 4,
      name: 'Coating & Finishing',
      shortName: 'Coating',
      subtitle: 'Zinc / phosphate plating & surface prep',
      categoryLabel: 'Scope 1/2 Finishing',
      tco2: coatingTco2,
      sharePct: coatingShare,
      riskLevel: classifyRisk(coatingScore),
      riskScore: coatingScore,
      openGaps: coatingGaps,
      fallbackUsed: forgingFallback,
      drivers: [
        `Finishing electricity (~35%): ${fmt(elecTotal * 0.35, 1)} tCO₂`,
        ...(processTotal > 0 ? [`Surface process share: ${fmt(processTotal * 0.25, 1)} tCO₂`] : []),
      ],
      bottleneck:
        coatingGaps > 0
          ? 'Sub-metered coating line data or process declaration missing.'
          : 'Allocated from shared plant utilities via mass allocation (α).',
      actionLabel: 'Check mass allocation',
      actionTo: '/allocation',
    },
    {
      id: 'export',
      step: 5,
      name: 'EU Export Gate',
      shortName: 'Export',
      subtitle: 'CBAM Passport, Data Quality & Verification',
      categoryLabel: `Status: ${status} · DQ ${dq}`,
      tco2: exportTco2,
      sharePct: 0,
      riskLevel: classifyRisk(exportScore),
      riskScore: exportScore,
      openGaps: openErrors + openGaps,
      fallbackUsed: dq !== 'A',
      drivers: [
        `Passport status: ${status}`,
        `Data quality label: ${dq}`,
        `Open validation errors: ${openErrors}`,
      ],
      bottleneck:
        status !== 'Externally Verified'
          ? `Passport is "${status}" — EU importer requires verified actuals to avoid default penalties.`
          : 'Audit trail and verification status ready for EU CBAM declarant.',
      actionLabel: 'Open Emissions Passport',
      actionTo: '/passport',
    },
  ]
}

/** Sample benchmark (500 t CN 7318 fasteners) used when no calculated workspace is active yet. */
const SAMPLE_STAGES: StageNode[] = [
  {
    id: 'wire-rod',
    step: 1,
    name: 'Wire Rod (Precursor)',
    shortName: 'Wire Rod',
    subtitle: 'Upstream steel mill SEE & supplier data',
    categoryLabel: 'Scope 3 Precursor',
    tco2: 785.0,
    sharePct: 68.4,
    riskLevel: 'EXTREME',
    riskScore: 86,
    openGaps: 1,
    fallbackUsed: true,
    drivers: ['Wire rod (525 t @ 1.495 tCO₂/t): 785.0 tCO₂'],
    bottleneck:
      'Supplier mill SEE is unverified / fallback-based, driving 68.4% of total embedded carbon.',
    actionLabel: 'Review precursor inputs',
    actionTo: '/allocation',
  },
  {
    id: 'forging',
    step: 2,
    name: 'Cold / Hot Forging',
    shortName: 'Forging',
    subtitle: 'Headers, presses & grid electricity draw',
    categoryLabel: 'Scope 2 Electricity',
    tco2: 148.9,
    sharePct: 13.0,
    riskLevel: 'MEDIUM',
    riskScore: 44,
    openGaps: 0,
    fallbackUsed: false,
    drivers: ['Grid electricity (208 MWh @ 0.716 tCO₂/MWh): 148.9 tCO₂'],
    bottleneck:
      'High Indian grid factor (0.716 tCO₂/MWh); switching 50% to renewable PPA cuts SEE.',
    actionLabel: 'Simulate renewable PPA',
    actionTo: '/insights',
  },
  {
    id: 'heat-treatment',
    step: 3,
    name: 'Heat Treatment',
    shortName: 'Heat Treat',
    subtitle: 'Annealing / hardening furnaces & fuels',
    categoryLabel: 'Scope 1 Fuel + Process',
    tco2: 134.2,
    sharePct: 11.7,
    riskLevel: 'HIGH',
    riskScore: 62,
    openGaps: 1,
    fallbackUsed: false,
    drivers: ['Furnace oil (43,000 L): 134.2 tCO₂'],
    bottleneck:
      'Furnace oil density (0.995 kg/L) flagged for verification; switching to natural gas lowers Scope 1.',
    actionLabel: 'Test fuel switch',
    actionTo: '/insights',
  },
  {
    id: 'coating',
    step: 4,
    name: 'Coating & Finishing',
    shortName: 'Coating',
    subtitle: 'Zinc / phosphate plating & surface prep',
    categoryLabel: 'Scope 1/2 Finishing',
    tco2: 79.4,
    sharePct: 6.9,
    riskLevel: 'LOW',
    riskScore: 24,
    openGaps: 0,
    fallbackUsed: false,
    drivers: ['Finishing line power & bath heating: 79.4 tCO₂'],
    bottleneck: 'Measured utility allocation complete; low CBAM compliance risk.',
    actionLabel: 'Check mass allocation',
    actionTo: '/allocation',
  },
  {
    id: 'export',
    step: 5,
    name: 'EU Export Gate',
    shortName: 'Export',
    subtitle: 'CBAM Passport, Data Quality & Verification',
    categoryLabel: 'Status: Draft · DQ B',
    tco2: 0,
    sharePct: 0,
    riskLevel: 'HIGH',
    riskScore: 64,
    openGaps: 2,
    fallbackUsed: true,
    drivers: [
      'Passport status: Draft',
      'Data quality label: B',
      '2 open data/verification items',
    ],
    bottleneck:
      'Passport is still in Draft; complete user/expert sign-off before EU customs declaration.',
    actionLabel: 'Open Emissions Passport',
    actionTo: '/passport',
  },
]

function stageIcon(id: string) {
  switch (id) {
    case 'wire-rod':
      return Layers
    case 'forging':
      return Factory
    case 'heat-treatment':
      return Flame
    case 'coating':
      return Sparkles
    default:
      return PackageCheck
  }
}

export function SupplyChainRiskMapPage() {
  const { workspaceId, state } = useServerWorkspace()
  const [insights, setInsights] = useState<Insights | null>(null)
  const [loading, setLoading] = useState(false)
  const [demoMode, setDemoMode] = useState(false)
  const [selectedId, setSelectedId] = useState<string>('wire-rod')

  const load = useCallback(async () => {
    if (!workspaceId) {
      setInsights(null)
      setDemoMode(true)
      return
    }
    setLoading(true)
    try {
      const data = await getInsights(workspaceId)
      setInsights(data)
      setDemoMode(false)
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 422) {
        setInsights(null)
        setDemoMode(true)
      } else {
        setInsights(null)
        setDemoMode(true)
      }
    } finally {
      setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void load()
  }, [load])

  const stages = useMemo(() => {
    if (!demoMode && insights) {
      return buildLiveStages(insights, state)
    }
    return SAMPLE_STAGES
  }, [demoMode, insights, state])

  const selectedStage = useMemo(
    () => stages.find((s) => s.id === selectedId) ?? stages[0],
    [stages, selectedId]
  )

  const totalTco2 = stages.reduce((sum, s) => sum + s.tco2, 0)
  const totalOpenGaps = stages.reduce((sum, s) => sum + s.openGaps, 0)
  const highestRiskStage = stages.reduce((prev, curr) =>
    curr.riskScore > prev.riskScore ? curr : prev
  )

  return (
    <>
      <CbamTopBar />
      <Main>
        <AssessmentPicker to='/supply-chain' />
        <SectorMapPreview />
        <div className='space-y-6'>
          <PageHeader
            title='Steel fastener supply chain risk map'
            description='Stage-by-stage factory flow (Wire Rod → Forging → Heat Treatment → Coating → Export) highlighting where missing data and high CBAM emissions sit.'
          >
            <Link className='text-sm underline' to='/sectors'>View sector assessments</Link>
            <Badge
              variant='outline'
              className={cn(
                'px-2.5 py-1 text-xs font-medium',
                demoMode
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                  : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
              )}
            >
              {demoMode ? 'Sample Benchmark (CN 7318 · 500 t)' : `Live Workspace · ${workspaceId}`}
            </Badge>
            {insights && (
              <Button
                variant='outline'
                size='sm'
                onClick={() => setDemoMode((d) => !d)}
              >
                {demoMode ? 'Use live data' : 'Preview benchmark'}
              </Button>
            )}
          </PageHeader>

          {demoMode && (
            <Alert>
              <AlertTriangle className='h-4 w-4' />
              <AlertTitle>Showing Fastener Benchmark Preview (CN 7318)</AlertTitle>
              <AlertDescription className='flex flex-wrap items-center justify-between gap-2'>
                <span>
                  Complete your workspace inputs and run calculation to map live facility emissions and data gaps across all 5 stages.
                </span>
                <Button asChild variant='outline' size='sm'>
                  <Link to='/workspace'>Go to Workspace</Link>
                </Button>
              </AlertDescription>
            </Alert>
          )}

          {loading && (
            <div className='flex items-center gap-2 text-sm text-muted-foreground'>
              <Loader2 className='h-4 w-4 animate-spin' />
              Loading workspace supply-chain telemetry...
            </div>
          )}

          {/* KPI Strip */}
          <div className='grid gap-4 sm:grid-cols-2 lg:grid-cols-4'>
            <Card>
              <CardHeader className='pb-2'>
                <CardDescription>Mapped Factory Emissions</CardDescription>
                <CardTitle className='text-2xl'>{fmt(totalTco2, 1)} tCO₂</CardTitle>
              </CardHeader>
              <CardContent className='text-xs text-muted-foreground'>
                Across 4 manufacturing stages + export gate
              </CardContent>
            </Card>
            <Card>
              <CardHeader className='pb-2'>
                <CardDescription>Highest-Risk Stage</CardDescription>
                <CardTitle className='flex items-center gap-2 text-2xl'>
                  {highestRiskStage.shortName}
                  <Badge
                    variant='outline'
                    className={RISK_BADGE_STYLE[highestRiskStage.riskLevel]}
                  >
                    {highestRiskStage.riskLevel}
                  </Badge>
                </CardTitle>
              </CardHeader>
              <CardContent className='text-xs text-muted-foreground'>
                Risk score {highestRiskStage.riskScore}/100 · {fmt(highestRiskStage.sharePct, 1)}% emissions share
              </CardContent>
            </Card>
            <Card>
              <CardHeader className='pb-2'>
                <CardDescription>Open Data Gaps Flagged</CardDescription>
                <CardTitle className='text-2xl'>{totalOpenGaps}</CardTitle>
              </CardHeader>
              <CardContent className='text-xs text-muted-foreground'>
                Stages with missing bills or unverified supplier SEE
              </CardContent>
            </Card>
            <Card>
              <CardHeader className='pb-2'>
                <CardDescription>Export Gate Status</CardDescription>
                <CardTitle className='text-2xl'>
                  {stages[4].riskLevel === 'LOW' ? 'Verified Ready' : 'Action Needed'}
                </CardTitle>
              </CardHeader>
              <CardContent className='text-xs text-muted-foreground'>
                {stages[4].categoryLabel}
              </CardContent>
            </Card>
          </div>

          {/* Interactive 5-Stage Factory Flow */}
          <Card>
            <CardHeader>
              <CardTitle className='flex items-center gap-2'>
                <Zap className='h-5 w-5 text-primary' />
                Factory Process Flow & Risk Badges
              </CardTitle>
              <CardDescription>
                Click any stage to inspect its emissions drivers, missing data gaps, and CBAM mitigation actions.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className='flex flex-col gap-3 lg:flex-row lg:items-stretch'>
                {stages.map((stage, idx) => {
                  const Icon = stageIcon(stage.id)
                  const isSelected = stage.id === selectedStage.id
                  return (
                    <div
                      key={stage.id}
                      className='flex flex-1 flex-col items-stretch lg:flex-row lg:items-center'
                    >
                      <button
                        type='button'
                        onClick={() => setSelectedId(stage.id)}
                        className={cn(
                          'flex w-full flex-1 flex-col justify-between rounded-xl border p-4 text-left transition-all hover:shadow-sm',
                          RISK_RING_STYLE[stage.riskLevel],
                          isSelected &&
                            'ring-2 ring-primary ring-offset-2 ring-offset-background'
                        )}
                      >
                        <div className='space-y-2'>
                          <div className='flex items-center justify-between gap-2'>
                            <span className='inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground'>
                              <Icon className='h-3.5 w-3.5' />
                              STEP {stage.step}
                            </span>
                            <Badge
                              variant='outline'
                              className={cn(
                                'text-[10px] font-bold tracking-wide',
                                RISK_BADGE_STYLE[stage.riskLevel]
                              )}
                            >
                              {stage.riskLevel} RISK
                            </Badge>
                          </div>

                          <div>
                            <p className='font-semibold leading-tight'>
                              {stage.name}
                            </p>
                            <p className='mt-0.5 text-xs text-muted-foreground'>
                              {stage.categoryLabel}
                            </p>
                          </div>
                        </div>

                        <div className='mt-4 space-y-1.5 border-t pt-3 text-xs'>
                          <div className='flex items-center justify-between'>
                            <span className='text-muted-foreground'>Emissions</span>
                            <span className='font-semibold'>
                              {stage.id === 'export'
                                ? 'Gate'
                                : `${fmt(stage.tco2, 1)} t (${fmt(stage.sharePct, 1)}%)`}
                            </span>
                          </div>
                          <div className='flex items-center justify-between'>
                            <span className='text-muted-foreground'>Data Gaps</span>
                            <span
                              className={cn(
                                'font-medium',
                                stage.openGaps > 0
                                  ? 'text-red-600 dark:text-red-400'
                                  : 'text-emerald-600 dark:text-emerald-400'
                              )}
                            >
                              {stage.openGaps > 0
                                ? `${stage.openGaps} open`
                                : 'Complete'}
                            </span>
                          </div>
                        </div>
                      </button>

                      {idx < stages.length - 1 && (
                        <div className='flex items-center justify-center py-1 lg:px-1.5 lg:py-0'>
                          <ArrowRight className='h-4 w-4 rotate-90 text-muted-foreground lg:rotate-0' />
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </CardContent>
          </Card>

          {/* Graphs: Stage Emissions & CBAM Risk Index */}
          <div className='grid gap-6 lg:grid-cols-2'>
            <Card>
              <CardHeader>
                <CardTitle>Stage Emissions Profile (tCO₂)</CardTitle>
                <CardDescription>
                  Absolute carbon footprint per stage, colour-coded by CBAM risk level. Click any bar to inspect.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <StageEmissionsChart
                  stages={stages}
                  selectedId={selectedStage.id}
                  onSelect={setSelectedId}
                />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>CBAM Risk & Data-Gap Index (0–100)</CardTitle>
                <CardDescription>
                  Composite score combining emission concentration, open data gaps, and fallback reliance.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <StageRiskIndexChart
                  stages={stages}
                  selectedId={selectedStage.id}
                  onSelect={setSelectedId}
                />
              </CardContent>
            </Card>
          </div>

          {/* Selected Stage Detail & Bottleneck Inspector */}
          <Card>
            <CardHeader>
              <div className='flex flex-wrap items-center justify-between gap-3'>
                <div className='space-y-1'>
                  <div className='flex items-center gap-2'>
                    <ShieldAlert className='h-5 w-5 text-primary' />
                    <CardTitle>
                      Stage {selectedStage.step}: {selectedStage.name}
                    </CardTitle>
                    <Badge
                      variant='outline'
                      className={RISK_BADGE_STYLE[selectedStage.riskLevel]}
                    >
                      {selectedStage.riskLevel} RISK · {selectedStage.riskScore}/100
                    </Badge>
                  </div>
                  <CardDescription>{selectedStage.subtitle}</CardDescription>
                </div>
                <Button asChild size='sm'>
                  <Link to={selectedStage.actionTo}>
                    {selectedStage.actionLabel}
                    <ArrowRight className='ml-1.5 h-4 w-4' />
                  </Link>
                </Button>
              </div>
            </CardHeader>
            <CardContent className='grid gap-4 md:grid-cols-2'>
              <div className='rounded-lg border bg-muted/30 p-4'>
                <p className='text-xs font-semibold uppercase tracking-wide text-muted-foreground'>
                  Primary Emissions / Status Drivers
                </p>
                <ul className='mt-2 space-y-1.5 text-sm'>
                  {selectedStage.drivers.map((d) => (
                    <li key={d} className='flex items-start gap-2'>
                      <CheckCircle2 className='mt-0.5 h-4 w-4 shrink-0 text-primary' />
                      <span>{d}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className='rounded-lg border bg-muted/30 p-4'>
                <p className='text-xs font-semibold uppercase tracking-wide text-muted-foreground'>
                  Key Bottleneck & CBAM Exposure
                </p>
                <p className='mt-2 text-sm leading-relaxed'>
                  {selectedStage.bottleneck}
                </p>
                <div className='mt-3 flex flex-wrap gap-2 text-xs text-muted-foreground'>
                  <span>
                    Open gaps: <strong>{selectedStage.openGaps}</strong>
                  </span>
                  <span>·</span>
                  <span>
                    Fallback factor:{' '}
                    <strong>{selectedStage.fallbackUsed ? 'Yes' : 'No'}</strong>
                  </span>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </Main>
    </>
  )
}
