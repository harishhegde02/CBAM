import type { ReactNode } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { VIZ_VARS, fmt } from '../insights/format'

export type RiskLevel = 'EXTREME' | 'HIGH' | 'MEDIUM' | 'LOW'

export interface StageNode {
  id: string
  step: number
  name: string
  shortName: string
  subtitle: string
  categoryLabel: string
  tco2: number
  sharePct: number
  riskLevel: RiskLevel
  riskScore: number // 0-100
  openGaps: number
  fallbackUsed: boolean
  drivers: string[]
  bottleneck: string
  actionLabel: string
  actionTo: '/workspace' | '/upload' | '/allocation' | '/insights' | '/passport'
}

const RISK_FILL: Record<RiskLevel, string> = {
  EXTREME: '#dc2626',
  HIGH: '#ea580c',
  MEDIUM: '#d97706',
  LOW: '#16a34a',
}

const AXIS = { fontSize: 12, fill: 'var(--muted-foreground)' }

function TooltipBox({ children }: { children: ReactNode }) {
  return (
    <div className='rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md'>
      {children}
    </div>
  )
}

/**
 * Dual-view Recharts bar chart:
 * - Emissions (tCO2) per manufacturing stage, colour-coded by CBAM risk level
 * - Risk score (0-100) comparison across the 5 factory stages
 */
export function StageEmissionsChart({
  stages,
  selectedId,
  onSelect,
}: {
  stages: StageNode[]
  selectedId: string
  onSelect: (id: string) => void
}) {
  const data = stages.map((s) => ({
    ...s,
    label: `${s.step}. ${s.shortName}`,
    tco2Label: `${fmt(s.tco2, 1)} t`,
  }))

  return (
    <div className={VIZ_VARS} style={{ height: 290 }}>
      <ResponsiveContainer width='100%' height='100%'>
        <BarChart
          data={data}
          margin={{ top: 16, right: 20, bottom: 8, left: 4 }}
          barCategoryGap={18}
        >
          <CartesianGrid vertical={false} stroke='var(--viz-grid)' />
          <XAxis
            dataKey='label'
            tick={AXIS}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            tick={AXIS}
            axisLine={false}
            tickLine={false}
            unit=' t'
            width={56}
          />
          <Tooltip
            cursor={{ fill: 'var(--muted)', opacity: 0.35 }}
            content={({ active, payload }) => {
              const item = active && (payload?.[0]?.payload as StageNode | undefined)
              if (!item) return null
              return (
                <TooltipBox>
                  <p className='font-semibold'>
                    {item.step}. {item.name}
                  </p>
                  <p>
                    {fmt(item.tco2, 2)} tCO₂ ({fmt(item.sharePct, 1)}% of total)
                  </p>
                  <p>
                    Risk: <span className='font-semibold'>{item.riskLevel}</span> ({item.riskScore}/100)
                  </p>
                  <p className='text-muted-foreground'>
                    Open gaps: {item.openGaps} · Fallback: {item.fallbackUsed ? 'Yes' : 'No'}
                  </p>
                </TooltipBox>
              )
            }}
          />
          <Bar
            dataKey='tco2'
            radius={[6, 6, 0, 0]}
            maxBarSize={56}
            onClick={(entry) => {
              if (entry?.id) onSelect(String(entry.id))
            }}
            className='cursor-pointer'
          >
            {data.map((entry) => (
              <Cell
                key={entry.id}
                fill={RISK_FILL[entry.riskLevel]}
                fillOpacity={entry.id === selectedId ? 1 : 0.72}
                stroke={entry.id === selectedId ? 'var(--foreground)' : 'none'}
                strokeWidth={entry.id === selectedId ? 2 : 0}
              />
            ))}
            <LabelList
              dataKey='tco2Label'
              position='top'
              style={{ fontSize: 11, fill: 'var(--foreground)', fontWeight: 500 }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Horizontal risk-index chart (0-100) highlighting data gaps + emission concentration. */
export function StageRiskIndexChart({
  stages,
  selectedId,
  onSelect,
}: {
  stages: StageNode[]
  selectedId: string
  onSelect: (id: string) => void
}) {
  const data = stages.map((s) => ({
    ...s,
    label: `${s.step}. ${s.shortName}`,
    scoreLabel: `${s.riskScore}/100 · ${s.riskLevel}`,
  }))

  return (
    <div className={VIZ_VARS} style={{ height: 290 }}>
      <ResponsiveContainer width='100%' height='100%'>
        <BarChart
          data={data}
          layout='vertical'
          margin={{ top: 8, right: 92, bottom: 8, left: 8 }}
          barCategoryGap={14}
        >
          <CartesianGrid horizontal={false} stroke='var(--viz-grid)' />
          <XAxis
            type='number'
            domain={[0, 100]}
            tick={AXIS}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            type='category'
            dataKey='label'
            width={118}
            tick={AXIS}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            cursor={{ fill: 'var(--muted)', opacity: 0.35 }}
            content={({ active, payload }) => {
              const item = active && (payload?.[0]?.payload as StageNode | undefined)
              if (!item) return null
              return (
                <TooltipBox>
                  <p className='font-semibold'>
                    {item.step}. {item.name}
                  </p>
                  <p>
                    CBAM Risk Score: {item.riskScore}/100 ({item.riskLevel})
                  </p>
                  <p className='text-muted-foreground'>{item.bottleneck}</p>
                </TooltipBox>
              )
            }}
          />
          <Bar
            dataKey='riskScore'
            radius={[0, 6, 6, 0]}
            maxBarSize={28}
            onClick={(entry) => {
              if (entry?.id) onSelect(String(entry.id))
            }}
            className='cursor-pointer'
          >
            {data.map((entry) => (
              <Cell
                key={entry.id}
                fill={RISK_FILL[entry.riskLevel]}
                fillOpacity={entry.id === selectedId ? 1 : 0.72}
                stroke={entry.id === selectedId ? 'var(--foreground)' : 'none'}
                strokeWidth={entry.id === selectedId ? 2 : 0}
              />
            ))}
            <LabelList
              dataKey='scoreLabel'
              position='right'
              style={{ fontSize: 11, fill: 'var(--foreground)' }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
