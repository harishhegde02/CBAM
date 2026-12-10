import type { ReactNode } from 'react'
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  ErrorBar,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { ForecastSeries, LiabilityTotal, MonthRow } from '@/lib/cbam-api'
import { VIZ_VARS, fmt } from '../insights/format'

const AXIS = { fontSize: 12, fill: 'var(--muted-foreground)' }
const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
]

function TooltipBox({ children }: { children: ReactNode }) {
  return (
    <div className='rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md'>
      {children}
    </div>
  )
}

/** Estimated certificate cost per quarter (central) with the P5-P95 range as error bars. */
export function LiabilityChart({ quarters }: { quarters: LiabilityTotal[] }) {
  const data = quarters.map((q) => ({
    ...q,
    label: q.key.split(' ')[0],
    range: [q.cost_eur - q.cost_p5_eur, q.cost_p95_eur - q.cost_eur],
  }))
  return (
    <div className={VIZ_VARS} style={{ height: 240 }}>
      <ResponsiveContainer width='100%' height='100%'>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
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
            width={64}
            tickFormatter={(v: number) => `€${fmt(v / 1000, 0)}k`}
          />
          <Tooltip
            cursor={{ fill: 'var(--muted)', opacity: 0.4 }}
            content={({ active, payload }) => {
              const q =
                active && (payload?.[0]?.payload as LiabilityTotal | undefined)
              if (!q) return null
              return (
                <TooltipBox>
                  <p className='font-semibold'>{q.key} · ESTIMATE</p>
                  <p>
                    €{fmt(q.cost_eur, 0)} (P5–P95 €{fmt(q.cost_p5_eur, 0)}–€
                    {fmt(q.cost_p95_eur, 0)})
                  </p>
                  <p>
                    {fmt(q.tonnes, 1)} t · {fmt(q.certificates, 1)} certificates
                  </p>
                  {q.shipments_without_liability > 0 && (
                    <p className='text-muted-foreground'>
                      {q.shipments_without_liability} shipment(s) without SEE
                      not included
                    </p>
                  )}
                </TooltipBox>
              )
            }}
          />
          <Bar
            dataKey='cost_eur'
            fill='var(--viz-1)'
            radius={[4, 4, 0, 0]}
            maxBarSize={56}
          >
            <ErrorBar
              dataKey='range'
              width={8}
              stroke='var(--foreground)'
              strokeWidth={1}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Monthly SEE against the target. Estimated months (no production data) use dashed dots. */
export function SeeChart({
  months,
  target,
}: {
  months: MonthRow[]
  target: number | null
}) {
  const data = months.map((m) => ({
    label: MONTHS[m.month - 1],
    see: m.see_tco2_per_t,
    estimated: m.production_source === 'pro_rated',
    row: m,
  }))
  const values = data.flatMap((d) => (d.see == null ? [] : [d.see]))
  if (target != null) values.push(target)
  const min = values.length ? Math.min(...values) : 0
  const max = values.length ? Math.max(...values) : 1
  const pad = Math.max((max - min) * 0.15, 0.05)
  return (
    <div className={VIZ_VARS} style={{ height: 240 }}>
      <ResponsiveContainer width='100%' height='100%'>
        <LineChart
          data={data}
          margin={{ top: 8, right: 16, bottom: 4, left: 8 }}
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
            width={56}
            domain={[Math.max(0, min - pad), max + pad]}
            tickFormatter={(v: number) => fmt(v, 2)}
          />
          {target != null && (
            <ReferenceLine
              y={target}
              stroke='var(--viz-2)'
              strokeDasharray='6 4'
              label={{
                value: `Target ${fmt(target, 2)}`,
                position: 'insideTopRight',
                fill: 'var(--muted-foreground)',
                fontSize: 12,
              }}
            />
          )}
          <Tooltip
            content={({ active, payload }) => {
              const d =
                active &&
                (payload?.[0]?.payload as (typeof data)[number] | undefined)
              if (!d) return null
              const m = d.row
              return (
                <TooltipBox>
                  <p className='font-semibold'>{m.label}</p>
                  {m.status === 'incomplete' ? (
                    <p>Incomplete: {m.missing_streams.join(', ')}</p>
                  ) : (
                    <>
                      <p>SEE {fmt(m.see_tco2_per_t ?? 0, 4)} tCO₂/t</p>
                      <p>{fmt(m.tco2 ?? 0, 1)} tCO₂ this month</p>
                      <p className='text-muted-foreground'>{m.see_basis}</p>
                    </>
                  )}
                </TooltipBox>
              )
            }}
          />
          <Line
            type='monotone'
            dataKey='see'
            stroke='var(--viz-1)'
            strokeWidth={2}
            connectNulls={false}
            dot={(props: {
              cx?: number
              cy?: number
              payload?: { estimated: boolean }
              index?: number
            }) => (
              <circle
                key={props.index}
                cx={props.cx}
                cy={props.cy}
                r={4}
                fill={
                  props.payload?.estimated
                    ? 'var(--background)'
                    : 'var(--viz-1)'
                }
                stroke='var(--viz-1)'
                strokeWidth={2}
              />
            )}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Cumulative actual vs projected for the year, with the forecast band at year end. */
export function ForecastChart({ series }: { series: ForecastSeries }) {
  const n = series.months_used
  const actualCum: number[] = []
  const projectedCum: number[] = []
  for (let i = 0; i < 12; i++) {
    const prevA = i > 0 ? actualCum[i - 1] : 0
    const prevP = i > 0 ? projectedCum[i - 1] : 0
    const a = series.monthly_actual[i]
    const p = series.monthly_projected[i]
    actualCum.push(a != null ? prevA + a : prevA)
    projectedCum.push(a != null ? prevA + a : prevP + (p ?? 0))
  }
  const data = MONTHS.map((label, i) => ({
    label,
    actual: i < n ? actualCum[i] : null,
    projected: i >= n - 1 ? projectedCum[i] : null,
    band:
      i === 11 && series.low != null && series.high != null
        ? [series.low, series.high]
        : i === n - 1
          ? [actualCum[i], actualCum[i]]
          : null,
  }))
  return (
    <div className={VIZ_VARS} style={{ height: 240 }}>
      <ResponsiveContainer width='100%' height='100%'>
        <ComposedChart
          data={data}
          margin={{ top: 8, right: 16, bottom: 4, left: 8 }}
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
            width={64}
            tickFormatter={(v: number) => fmt(v, 0)}
          />
          <Tooltip
            content={({ active, payload, label }) => {
              if (!active || !payload?.length) return null
              const d = payload[0].payload as (typeof data)[number]
              return (
                <TooltipBox>
                  <p className='font-semibold'>{label}</p>
                  {d.actual != null && (
                    <p>
                      Actual to date {fmt(d.actual, 1)} {series.unit}
                    </p>
                  )}
                  {d.projected != null && d.actual == null && (
                    <p>
                      Projected {fmt(d.projected, 1)} {series.unit}
                    </p>
                  )}
                  {d.band && label === 'Dec' && (
                    <p className='text-muted-foreground'>
                      Band {fmt(d.band[0], 1)}–{fmt(d.band[1], 1)}
                    </p>
                  )}
                </TooltipBox>
              )
            }}
          />
          <Area
            dataKey='band'
            stroke='none'
            fill='var(--viz-2)'
            fillOpacity={0.18}
            connectNulls
            isAnimationActive={false}
          />
          <Line
            dataKey='actual'
            stroke='var(--viz-1)'
            strokeWidth={2}
            dot={false}
          />
          <Line
            dataKey='projected'
            stroke='var(--viz-2)'
            strokeWidth={2}
            strokeDasharray='6 4'
            dot={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}
