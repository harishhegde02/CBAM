import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  AlertOctagon,
  AlertTriangle,
  Bell,
  CalendarClock,
  Gavel,
  Info,
  Loader2,
  Ship,
  TrendingUp,
  Users,
} from 'lucide-react'
import { toast } from 'sonner'
import { useCbamStore } from '@/stores/cbam-store'
import {
  ApiError,
  checkShipment,
  createEuCustomer,
  createShipment,
  dismissAnomaly,
  estimatePenalty,
  getComplianceSettings,
  getComplianceSummary,
  getNotifications,
  markNotificationRead,
  saveComplianceSettings,
  saveMonthlyProduction,
  setOtherKnownImports,
  type AlertLevel,
  type BillAnomaly,
  type ComplianceNotification,
  type ComplianceSettings,
  type ComplianceSummary,
  type ForecastSeries,
  type PenaltyEstimate,
  type ShipmentCheck,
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
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
import { Main } from '@/components/layout/main'
import { CbamTopBar } from '../components/cbam-top-bar'
import { PageHeader } from '../components/page-header'
import { VIZ_VARS, fmt } from '../insights/format'
import { ForecastChart, LiabilityChart, SeeChart } from './charts'

const eur = (n: number | null | undefined, d = 0) =>
  n == null ? '–' : `€${fmt(n, d)}`

const LEVEL_BAR: Record<AlertLevel, string> = {
  info: 'bg-[var(--viz-1)]',
  warning: 'bg-[var(--viz-2)]',
  critical: 'bg-destructive',
}

const METHOD_LABEL: Record<ForecastSeries['method'], string> = {
  run_rate: 'Run-rate',
  linear: 'Linear trend',
  none: 'No data yet',
}

function LevelBadge({ level }: { level: AlertLevel | null }) {
  if (!level) return <Badge variant='outline'>below 70 %</Badge>
  return (
    <Badge
      variant={level === 'critical' ? 'destructive' : 'outline'}
      className={cn(
        level === 'warning' &&
          'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200',
        level === 'info' &&
          'border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-800 dark:bg-sky-950 dark:text-sky-200'
      )}
    >
      {level}
    </Badge>
  )
}

function EstimateBadge() {
  return (
    <Badge variant='outline' className='font-semibold tracking-wide'>
      ESTIMATE
    </Badge>
  )
}

function Section({
  icon,
  title,
  description,
  action,
  children,
}: {
  icon: ReactNode
  title: string
  description?: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <Card className='min-w-0'>
      <CardHeader className='flex flex-row items-start justify-between gap-3 space-y-0'>
        <div className='space-y-1'>
          <CardTitle className='flex items-center gap-2 text-base'>
            {icon}
            {title}
          </CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </div>
        {action}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

function Field({
  label,
  children,
  className,
}: {
  label: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={cn('space-y-1.5', className)}>
      <Label className='text-xs text-muted-foreground'>{label}</Label>
      {children}
    </div>
  )
}

function Stat({
  label,
  value,
  sub,
}: {
  label: string
  value: string
  sub?: string
}) {
  return (
    <div className='rounded-lg border p-3'>
      <p className='text-xs text-muted-foreground'>{label}</p>
      <p className='text-xl font-semibold tabular-nums'>{value}</p>
      {sub && <p className='mt-0.5 text-xs text-muted-foreground'>{sub}</p>}
    </div>
  )
}

const today = () => new Date().toISOString().slice(0, 10)

export function CompliancePage() {
  const storeWorkspace = useCbamStore((s) => s.workspace.installation_id.trim())
  const actor = useCbamStore((s) => s.actingAs.name) || 'user'
  const [workspaceId, setWorkspaceId] = useState(storeWorkspace || 'WS-DEMO')
  const [year, setYear] = useState(new Date().getFullYear())
  const [summary, setSummary] = useState<ComplianceSummary | null>(null)
  const [settings, setSettings] = useState<ComplianceSettings | null>(null)
  const [notifications, setNotifications] = useState<ComplianceNotification[]>(
    []
  )
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!workspaceId.trim()) return
    setLoading(true)
    try {
      // Sequential: summary and notifications both store new alerts idempotently.
      const s = await getComplianceSummary(workspaceId, year)
      const [cfg, notes] = await Promise.all([
        getComplianceSettings(workspaceId, year),
        getNotifications(workspaceId, year),
      ])
      setSummary(s)
      setSettings(cfg)
      setNotifications(notes)
      setError(null)
    } catch (cause) {
      setSummary(null)
      setError(
        cause instanceof ApiError && cause.status === 404
          ? `Workspace "${workspaceId}" not found. Create it on the Workspace page, or load the demo set (python -m app.db.seed --demo).`
          : cause instanceof Error
            ? cause.message
            : 'Could not load the compliance summary.'
      )
    } finally {
      setLoading(false)
    }
  }, [workspaceId, year])

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0)
    return () => clearTimeout(timer)
  }, [load])

  const unread = notifications.filter((n) => !n.read_at)

  return (
    <>
      <CbamTopBar />
      <Main>
        <PageHeader
          title='Compliance monitor'
          description='Your shipments per EU buyer against the 50 t CBAM threshold, the certificate liability they create, your SEE target and carbon budget, bill anomalies and deadlines. Every number comes from the deterministic engine; cost and penalty figures are estimates.'
        >
          <Input
            aria-label='Workspace ID'
            className='w-36'
            value={workspaceId}
            onChange={(e) => setWorkspaceId(e.target.value)}
            onBlur={() => void load()}
          />
          <Select
            value={String(year)}
            onValueChange={(v) => setYear(Number(v))}
          >
            <SelectTrigger className='w-24' aria-label='Year'>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[2026, 2027, 2028].map((y) => (
                <SelectItem key={y} value={String(y)}>
                  {y}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            variant='outline'
            onClick={() => void load()}
            disabled={loading}
          >
            {loading && <Loader2 className='size-4 animate-spin' />}
            Refresh
          </Button>
        </PageHeader>

        {error && (
          <Alert variant='destructive' className='mb-4'>
            <AlertTitle>Cannot load the compliance monitor</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        {summary && (
          <div className='space-y-6'>
            <AlertBanner summary={summary} />
            <div className={cn('grid gap-6 xl:grid-cols-2', VIZ_VARS)}>
              <div className='min-w-0 xl:col-span-2'>
                <CustomersSection
                  summary={summary}
                  workspaceId={workspaceId}
                  actor={actor}
                  onChange={load}
                />
              </div>
              <ShipmentSection
                summary={summary}
                workspaceId={workspaceId}
                actor={actor}
                onChange={load}
              />
              <DeadlinesSection
                summary={summary}
                notifications={unread}
                onRead={async (id) => {
                  await markNotificationRead(id, actor)
                  await load()
                }}
              />
              <LiabilitySection summary={summary} />
              <BudgetSection
                summary={summary}
                settings={settings}
                workspaceId={workspaceId}
                actor={actor}
                onChange={load}
              />
              <div className='min-w-0 xl:col-span-2'>
                <ForecastSection summary={summary} />
              </div>
              <AnomaliesSection
                summary={summary}
                actor={actor}
                onChange={load}
              />
              <PenaltySection summary={summary} workspaceId={workspaceId} />
            </div>
          </div>
        )}
      </Main>
    </>
  )
}

// ---------------------------------------------------------------------
// Alert banner
// ---------------------------------------------------------------------

function AlertBanner({ summary }: { summary: ComplianceSummary }) {
  if (summary.alerts.length === 0) {
    return (
      <Alert>
        <Info className='size-4' />
        <AlertTitle>No open alerts for {summary.year}</AlertTitle>
        <AlertDescription>
          All buyers are below 70 % of the threshold and no target is exceeded.
        </AlertDescription>
      </Alert>
    )
  }
  const groups: [AlertLevel, ReactNode, string][] = [
    ['critical', <AlertOctagon key='c' className='size-4' />, 'Critical'],
    ['warning', <AlertTriangle key='w' className='size-4' />, 'Warning'],
    ['info', <Info key='i' className='size-4' />, 'Info'],
  ]
  return (
    <div className='space-y-2'>
      {groups.map(([level, icon, title]) => {
        const items = summary.alerts.filter((a) => a.level === level)
        if (!items.length) return null
        return (
          <Alert
            key={level}
            variant={level === 'critical' ? 'destructive' : 'default'}
            className={cn(
              level === 'warning' &&
                'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100'
            )}
          >
            {icon}
            <AlertTitle>
              {title} ({items.length})
            </AlertTitle>
            <AlertDescription>
              <ul className='list-disc space-y-0.5 pl-4'>
                {items.map((a, i) => (
                  <li key={`${a.code}-${i}`}>{a.message}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------------
// Customers and the 50 t threshold
// ---------------------------------------------------------------------

function CustomersSection({
  summary,
  workspaceId,
  actor,
  onChange,
}: {
  summary: ComplianceSummary
  workspaceId: string
  actor: string
  onChange: () => Promise<void>
}) {
  const [form, setForm] = useState({
    name: '',
    country: '',
    authorised: false,
    date: '',
  })
  const [other, setOther] = useState<Record<number, string>>({})

  const add = async () => {
    try {
      await createEuCustomer({
        workspace_id: workspaceId,
        name: form.name,
        country: form.country || null,
        authorised_declarant: form.authorised,
        authorised_date: form.authorised && form.date ? form.date : null,
        actor,
      })
      setForm({ name: '', country: '', authorised: false, date: '' })
      toast.success('Buyer added.')
      await onChange()
    } catch (cause) {
      toast.error(
        cause instanceof Error ? cause.message : 'Could not add the buyer.'
      )
    }
  }

  const saveOther = async (id: number) => {
    const value = Number(other[id])
    if (!Number.isFinite(value) || value < 0)
      return toast.error('Enter tonnes ≥ 0.')
    try {
      await setOtherKnownImports(id, summary.year, value, actor)
      await onChange()
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not save.')
    }
  }

  return (
    <Section
      icon={<Users className='size-4' />}
      title={`EU buyers and the 50 t threshold (${summary.year})`}
      description='You only see your own shipments. Add the buyer’s other CBAM imports you know of to get “buyer total (known)” — the real total may be higher.'
    >
      <div className='overflow-x-auto'>
        <Table className='min-w-[720px]'>
          <TableHeader>
            <TableRow>
              <TableHead>Buyer</TableHead>
              <TableHead className='text-right'>Your shipments</TableHead>
              <TableHead className='text-right'>Other known</TableHead>
              <TableHead className='text-right'>Buyer total (known)</TableHead>
              <TableHead className='w-[28%]'>Progress to 50 t</TableHead>
              <TableHead>Declarant</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {summary.thresholds.length === 0 && (
              <TableRow>
                <TableCell
                  colSpan={6}
                  className='py-6 text-center text-muted-foreground'
                >
                  No buyers yet.
                </TableCell>
              </TableRow>
            )}
            {summary.thresholds.map((t) => {
              const pct = Math.min(100, t.share * 100)
              const projectedPct = Math.min(
                100,
                (t.projected_t / t.threshold_t) * 100
              )
              return (
                <TableRow key={t.customer_id}>
                  <TableCell className='font-medium'>
                    {t.customer_name}
                  </TableCell>
                  <TableCell className='text-right tabular-nums'>
                    {fmt(t.shipped_t, 1)} t
                    {t.planned_t > 0 && (
                      <span className='block text-xs text-muted-foreground'>
                        +{fmt(t.planned_t, 1)} t planned
                      </span>
                    )}
                  </TableCell>
                  <TableCell className='text-right'>
                    <div className='flex items-center justify-end gap-1'>
                      <Input
                        aria-label={`Other known imports of ${t.customer_name}`}
                        className='h-8 w-20 text-right'
                        inputMode='decimal'
                        value={other[t.customer_id] ?? String(t.other_known_t)}
                        onChange={(e) =>
                          setOther({
                            ...other,
                            [t.customer_id]: e.target.value,
                          })
                        }
                      />
                      {other[t.customer_id] !== undefined &&
                        Number(other[t.customer_id]) !== t.other_known_t && (
                          <Button
                            size='sm'
                            variant='outline'
                            onClick={() => void saveOther(t.customer_id)}
                          >
                            Save
                          </Button>
                        )}
                    </div>
                  </TableCell>
                  <TableCell className='text-right font-semibold tabular-nums'>
                    {fmt(t.buyer_total_known_t, 1)} t
                  </TableCell>
                  <TableCell>
                    <div className='flex items-center gap-2'>
                      <div
                        className='relative h-2.5 flex-1 overflow-hidden rounded-full bg-muted'
                        role='progressbar'
                        aria-valuenow={Math.round(t.share * 100)}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label={`${t.customer_name}: ${fmt(t.share * 100, 0)} % of 50 t`}
                      >
                        {projectedPct > pct && (
                          <div
                            className='absolute inset-y-0 left-0 bg-muted-foreground/25'
                            style={{ width: `${projectedPct}%` }}
                          />
                        )}
                        <div
                          className={cn(
                            'absolute inset-y-0 left-0 rounded-full',
                            t.level
                              ? LEVEL_BAR[t.level]
                              : 'bg-muted-foreground/60'
                          )}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <span className='w-12 text-right text-xs tabular-nums'>
                        {fmt(t.share * 100, 0)} %
                      </span>
                      <LevelBadge level={t.level} />
                    </div>
                  </TableCell>
                  <TableCell>
                    {t.authorised_declarant ? (
                      <Badge variant='secondary'>
                        Authorised
                        {t.authorised_date ? ` ${t.authorised_date}` : ''}
                      </Badge>
                    ) : (
                      <Badge variant={t.exceeded ? 'destructive' : 'outline'}>
                        Not authorised
                      </Badge>
                    )}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>

      <div className='mt-4 grid gap-3 rounded-lg border p-3 sm:grid-cols-[2fr_1fr_auto_1fr_auto] sm:items-end'>
        <Field label='New buyer'>
          <Input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder='Company name'
          />
        </Field>
        <Field label='Country'>
          <Input
            value={form.country}
            onChange={(e) => setForm({ ...form, country: e.target.value })}
            placeholder='DE'
          />
        </Field>
        <label className='flex items-center gap-2 pb-2 text-sm'>
          <Checkbox
            checked={form.authorised}
            onCheckedChange={(v) =>
              setForm({ ...form, authorised: v === true })
            }
          />
          Authorised declarant
        </label>
        <Field label='Authorised since'>
          <Input
            type='date'
            value={form.date}
            disabled={!form.authorised}
            onChange={(e) => setForm({ ...form, date: e.target.value })}
          />
        </Field>
        <Button onClick={() => void add()} disabled={!form.name.trim()}>
          Add buyer
        </Button>
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Add shipment with "check before shipping"
// ---------------------------------------------------------------------

function ShipmentSection({
  summary,
  workspaceId,
  actor,
  onChange,
}: {
  summary: ComplianceSummary
  workspaceId: string
  actor: string
  onChange: () => Promise<void>
}) {
  const [form, setForm] = useState({
    customer: '',
    date: today(),
    tonnes: '',
    invoice: '',
    status: 'planned' as 'planned' | 'shipped',
  })
  const [check, setCheck] = useState<ShipmentCheck | null>(null)
  const [busy, setBusy] = useState(false)
  const tonnes = Number(form.tonnes)
  const valid = form.customer && form.date && tonnes > 0

  const runCheck = async () => {
    if (!valid) return
    try {
      setCheck(
        await checkShipment({
          workspace_id: workspaceId,
          customer_id: Number(form.customer),
          ship_date: form.date,
          tonnes,
        })
      )
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Check failed.')
    }
  }

  const record = async () => {
    setBusy(true)
    try {
      const result = await createShipment({
        workspace_id: workspaceId,
        customer_id: Number(form.customer),
        ship_date: form.date,
        tonnes,
        invoice_ref: form.invoice,
        status: form.status,
        actor,
      })
      toast.success(`Shipment ${result.shipment.invoice_ref} recorded.`)
      setForm({ ...form, tonnes: '', invoice: '' })
      setCheck(null)
      await onChange()
    } catch (cause) {
      toast.error(
        cause instanceof ApiError && cause.status === 409
          ? cause.message
          : cause instanceof Error
            ? cause.message
            : 'Could not record the shipment.'
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section
      icon={<Ship className='size-4' />}
      title='Add a shipment'
      description='The shipment is pinned to the current passport version. Check it against the buyer’s 50 t threshold before shipping.'
    >
      <div className='grid gap-3 sm:grid-cols-2'>
        <Field label='Buyer'>
          <Select
            value={form.customer}
            onValueChange={(v) => {
              setForm({ ...form, customer: v })
              setCheck(null)
            }}
          >
            <SelectTrigger>
              <SelectValue placeholder='Choose a buyer' />
            </SelectTrigger>
            <SelectContent>
              {summary.thresholds.map((t) => (
                <SelectItem key={t.customer_id} value={String(t.customer_id)}>
                  {t.customer_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <Field label='Ship date'>
          <Input
            type='date'
            value={form.date}
            onChange={(e) => {
              setForm({ ...form, date: e.target.value })
              setCheck(null)
            }}
          />
        </Field>
        <Field label='Tonnes'>
          <Input
            inputMode='decimal'
            value={form.tonnes}
            onChange={(e) => {
              setForm({ ...form, tonnes: e.target.value })
              setCheck(null)
            }}
            placeholder='e.g. 6'
          />
        </Field>
        <Field label='Invoice reference'>
          <Input
            value={form.invoice}
            onChange={(e) => setForm({ ...form, invoice: e.target.value })}
          />
        </Field>
        <Field label='Status'>
          <Select
            value={form.status}
            onValueChange={(v) =>
              setForm({ ...form, status: v as 'planned' | 'shipped' })
            }
          >
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value='planned'>Planned</SelectItem>
              <SelectItem value='shipped'>Shipped</SelectItem>
            </SelectContent>
          </Select>
        </Field>
      </div>

      {check && (
        <Alert
          className='mt-4'
          variant={
            check.alerts.some((a) => a.level === 'critical')
              ? 'destructive'
              : 'default'
          }
        >
          {check.crosses_threshold ? (
            <AlertOctagon className='size-4' />
          ) : (
            <Info className='size-4' />
          )}
          <AlertTitle>
            {fmt(check.before_t, 2)} t → {fmt(check.after_t, 2)} t of{' '}
            {fmt(check.threshold_t, 0)} t in {check.year}
          </AlertTitle>
          <AlertDescription>
            {check.message ??
              'This shipment stays below 70 % of the threshold.'}
          </AlertDescription>
        </Alert>
      )}

      <div className='mt-4 flex flex-wrap gap-2'>
        <Button
          variant='outline'
          onClick={() => void runCheck()}
          disabled={!valid}
        >
          Check before shipping
        </Button>
        <Button
          onClick={() => void record()}
          disabled={!valid || !form.invoice.trim() || busy}
        >
          {busy && <Loader2 className='size-4 animate-spin' />}
          Record shipment
        </Button>
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Liability
// ---------------------------------------------------------------------

function LiabilitySection({ summary }: { summary: ComplianceSummary }) {
  const l = summary.liability
  const warned = l.shipments.filter((s) => s.warnings.length > 0)
  return (
    <Section
      icon={<TrendingUp className='size-4' />}
      title='Certificate liability by quarter'
      description={l.formula}
      action={<EstimateBadge />}
    >
      <div className='mb-4 grid grid-cols-3 gap-3'>
        <Stat label='Tonnes' value={`${fmt(l.year_total.tonnes, 1)} t`} />
        <Stat
          label='Certificates'
          value={fmt(l.year_total.certificates, 1)}
          sub={`P5–P95 ${fmt(l.year_total.certificates_p5, 1)}–${fmt(l.year_total.certificates_p95, 1)}`}
        />
        <Stat
          label='Cost (estimate)'
          value={eur(l.year_total.cost_eur)}
          sub={`P5–P95 ${eur(l.year_total.cost_p5_eur)}–${eur(l.year_total.cost_p95_eur)}`}
        />
      </div>
      <LiabilityChart quarters={l.by_quarter} />
      {l.by_customer.length > 0 && (
        <Table className='mt-3'>
          <TableHeader>
            <TableRow>
              <TableHead>Buyer</TableHead>
              <TableHead className='text-right'>Tonnes</TableHead>
              <TableHead className='text-right'>Certificates</TableHead>
              <TableHead className='text-right'>Cost (P5–P95)</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {l.by_customer.map((c) => (
              <TableRow key={c.key}>
                <TableCell>{c.key}</TableCell>
                <TableCell className='text-right tabular-nums'>
                  {fmt(c.tonnes, 1)}
                </TableCell>
                <TableCell className='text-right tabular-nums'>
                  {fmt(c.certificates, 1)}
                </TableCell>
                <TableCell className='text-right tabular-nums'>
                  {eur(c.cost_eur)}{' '}
                  <span className='text-xs text-muted-foreground'>
                    ({eur(c.cost_p5_eur)}–{eur(c.cost_p95_eur)})
                  </span>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {warned.length > 0 && (
        <ul className='mt-3 space-y-1 text-xs text-muted-foreground'>
          {warned.map((s) => (
            <li key={s.shipment_id}>
              <span className='font-medium text-foreground'>
                {s.invoice_ref}
              </span>
              {s.passport_version != null &&
                ` (passport v${s.passport_version}, ${s.passport_status})`}
              : {s.warnings.join(' ')}
            </li>
          ))}
        </ul>
      )}
      <p className='mt-3 text-xs text-muted-foreground'>{l.disclaimer}</p>
    </Section>
  )
}

// ---------------------------------------------------------------------
// SEE target / carbon budget
// ---------------------------------------------------------------------

function BudgetSection({
  summary,
  settings,
  workspaceId,
  actor,
  onChange,
}: {
  summary: ComplianceSummary
  settings: ComplianceSettings | null
  workspaceId: string
  actor: string
  onChange: () => Promise<void>
}) {
  const b = summary.budget
  const [target, setTarget] = useState(settings?.target_see?.toString() ?? '')
  const [budget, setBudget] = useState(
    settings?.annual_budget_tco2?.toString() ?? ''
  )
  const [prod, setProd] = useState({ month: '1', product: '', wire: '' })

  useEffect(() => {
    const timer = setTimeout(() => {
      setTarget(settings?.target_see?.toString() ?? '')
      setBudget(settings?.annual_budget_tco2?.toString() ?? '')
    }, 0)
    return () => clearTimeout(timer)
  }, [settings])

  const save = async () => {
    try {
      await saveComplianceSettings({
        workspace_id: workspaceId,
        year: summary.year,
        target_see: target ? Number(target) : null,
        annual_budget_tco2: budget ? Number(budget) : null,
        benchmark_tco2_per_t: settings?.benchmark_tco2_per_t ?? 0,
        cscf: settings?.cscf ?? 1,
        carbon_price_paid_eur_per_t: settings?.carbon_price_paid_eur_per_t ?? 0,
        actor,
      })
      toast.success('Target saved.')
      await onChange()
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not save.')
    }
  }

  const saveProd = async () => {
    try {
      await saveMonthlyProduction({
        workspace_id: workspaceId,
        year: summary.year,
        month: Number(prod.month),
        product_t: Number(prod.product),
        wire_rod_t: prod.wire ? Number(prod.wire) : null,
        actor,
      })
      toast.success('Monthly production saved.')
      setProd({ ...prod, product: '', wire: '' })
      await onChange()
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not save.')
    }
  }

  const estimated = b.months.some((m) => m.production_source === 'pro_rated')
  const incomplete = b.months.filter((m) => m.status === 'incomplete')

  return (
    <Section
      icon={<TrendingUp className='size-4' />}
      title='SEE target and carbon budget'
      description='Monthly SEE from bills split across months by days, run through the engine.'
    >
      <div className='mb-4 grid grid-cols-3 gap-3'>
        <Stat
          label='Latest month SEE'
          value={b.latest_see != null ? fmt(b.latest_see, 3) : '–'}
          sub={
            b.target_see != null
              ? `target ${fmt(b.target_see, 2)} tCO₂/t`
              : 'no target set'
          }
        />
        <Stat
          label='Cumulative tCO₂'
          value={fmt(b.cumulative_tco2, 1)}
          sub={`${b.complete_months} complete month(s)`}
        />
        <Stat
          label='Projected year'
          value={
            b.projected_annual_tco2 != null
              ? fmt(b.projected_annual_tco2, 0)
              : '–'
          }
          sub={
            b.annual_budget_tco2 != null
              ? `budget ${fmt(b.annual_budget_tco2, 0)} tCO₂`
              : 'no budget set'
          }
        />
      </div>
      <SeeChart months={b.months} target={b.target_see} />
      <div className='mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground'>
        <span className='flex items-center gap-1'>
          <span className='inline-block size-2.5 rounded-full bg-[var(--viz-1)]' />{' '}
          engine – monthly production data
        </span>
        <span className='flex items-center gap-1'>
          <span className='inline-block size-2.5 rounded-full border-2 border-[var(--viz-1)]' />{' '}
          estimated – no monthly production data
        </span>
      </div>
      {estimated && (
        <p className='mt-2 text-xs text-muted-foreground'>
          Hollow points: SEE estimated – no monthly production data (product and
          wire-rod tonnes pro-rated by days).
        </p>
      )}
      {incomplete.length > 0 && (
        <Alert className='mt-3'>
          <AlertTriangle className='size-4' />
          <AlertTitle>Incomplete months (no tCO₂ shown)</AlertTitle>
          <AlertDescription>
            <ul className='list-disc pl-4'>
              {incomplete.map((m) => (
                <li key={m.month}>
                  {m.label}: missing {m.missing_streams.join(', ')}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      <div className='mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end'>
        <Field label='Target SEE (tCO₂/t)'>
          <Input
            inputMode='decimal'
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          />
        </Field>
        <Field label='Annual budget (tCO₂)'>
          <Input
            inputMode='decimal'
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </Field>
        <Button variant='outline' onClick={() => void save()}>
          Save target
        </Button>
      </div>
      <div className='mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end'>
        <Field label='Month'>
          <Select
            value={prod.month}
            onValueChange={(v) => setProd({ ...prod, month: v })}
          >
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Array.from({ length: 12 }, (_, i) => (
                <SelectItem key={i} value={String(i + 1)}>
                  {new Date(2026, i, 1).toLocaleString(undefined, {
                    month: 'short',
                  })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <Field label='Product (t)'>
          <Input
            inputMode='decimal'
            value={prod.product}
            onChange={(e) => setProd({ ...prod, product: e.target.value })}
          />
        </Field>
        <Field label='Wire rod (t)'>
          <Input
            inputMode='decimal'
            value={prod.wire}
            onChange={(e) => setProd({ ...prod, wire: e.target.value })}
          />
        </Field>
        <Button
          variant='outline'
          onClick={() => void saveProd()}
          disabled={!(Number(prod.product) > 0)}
        >
          Save production
        </Button>
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Forecast
// ---------------------------------------------------------------------

function ForecastTile({
  series,
  money,
}: {
  series: ForecastSeries
  money?: boolean
}) {
  const show = (n: number | null) =>
    money ? eur(n) : n == null ? '–' : `${fmt(n, 1)} ${series.unit}`
  return (
    <div className='rounded-lg border p-3'>
      <div className='flex items-center justify-between'>
        <p className='text-sm font-medium capitalize'>{series.quantity}</p>
        <Badge variant='outline'>{METHOD_LABEL[series.method]}</Badge>
      </div>
      <p className='mt-1 text-2xl font-semibold tabular-nums'>
        {show(series.central)}
      </p>
      <p className='text-xs text-muted-foreground'>
        band {show(series.low)} – {show(series.high)}
      </p>
      <p className='mt-2 text-xs text-muted-foreground'>
        To date {show(series.actual_to_date)} · based on {series.months_used}{' '}
        month(s)
        {series.method === 'linear' &&
          series.run_rate != null &&
          ` · run-rate ${show(series.run_rate)}`}
      </p>
      <p className='mt-1 text-xs text-muted-foreground'>
        Band: {series.band_basis}
      </p>
      {series.pro_rated_months.length > 0 && (
        <p className='mt-1 text-xs text-amber-700 dark:text-amber-300'>
          Pro-rated months: {series.pro_rated_months.join(', ')}
        </p>
      )}
    </div>
  )
}

function ForecastSection({ summary }: { summary: ComplianceSummary }) {
  const f = summary.forecast
  return (
    <Section
      icon={<TrendingUp className='size-4' />}
      title={`Year-end forecast ${f.year}`}
      description={`As of ${f.as_of}. Run-rate by default; linear trend when 4 or more months of data exist.`}
      action={<EstimateBadge />}
    >
      <div className='grid gap-4 lg:grid-cols-[2fr_3fr]'>
        <div className='grid gap-3'>
          <ForecastTile series={f.tco2} />
          <ForecastTile series={f.shipped_t} />
          <ForecastTile series={f.cbam_cost_eur} money />
        </div>
        <div>
          <p className='mb-2 text-sm font-medium'>
            Cumulative tCO₂: actual (solid) and projected (dashed), band at year
            end
          </p>
          <ForecastChart series={f.tco2} />
          <ul className='mt-3 list-disc space-y-0.5 pl-4 text-xs text-muted-foreground'>
            {f.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Anomalies
// ---------------------------------------------------------------------

function AnomaliesSection({
  summary,
  actor,
  onChange,
}: {
  summary: ComplianceSummary
  actor: string
  onChange: () => Promise<void>
}) {
  const report = summary.anomalies
  const [target, setTarget] = useState<BillAnomaly | null>(null)
  const [reason, setReason] = useState('')
  const [name, setName] = useState(actor === 'user' ? '' : actor)

  const submit = async () => {
    if (!target) return
    try {
      await dismissAnomaly(target.id, reason, name)
      toast.success('Anomaly dismissed. The bill data is unchanged.')
      setTarget(null)
      setReason('')
      await onChange()
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not dismiss.')
    }
  }

  return (
    <Section
      icon={<AlertTriangle className='size-4' />}
      title='Bill anomalies'
      description={`Robust z-score (median/MAD) > ${report.thresholds.z_score} or change vs previous period > ±${fmt(
        (report.thresholds.pct_change ?? 0) * 100,
        0
      )} %. At least ${report.thresholds.min_periods} periods per stream.`}
    >
      <div className='mb-3 flex flex-wrap gap-2'>
        {report.streams.map((s) => (
          <Badge
            key={s.stream}
            variant={s.status === 'ok' ? 'secondary' : 'outline'}
          >
            {s.stream}: {s.periods} periods
            {s.status === 'not_enough_history' && ' – not enough history'}
          </Badge>
        ))}
        {report.streams.length === 0 && (
          <p className='text-sm text-muted-foreground'>No dated bills yet.</p>
        )}
      </div>
      {report.anomalies.length === 0 ? (
        <p className='text-sm text-muted-foreground'>
          No unusual bill periods.
        </p>
      ) : (
        <ul className='space-y-3'>
          {report.anomalies.map((a) => (
            <li
              key={a.id}
              className={cn(
                'rounded-lg border p-3',
                a.status === 'dismissed' && 'opacity-60'
              )}
            >
              <div className='flex items-start justify-between gap-2'>
                <div>
                  <p className='text-sm font-medium'>
                    {a.stream} · {a.period_start} – {a.period_end}
                  </p>
                  <p className='text-xs text-muted-foreground'>{a.filename}</p>
                </div>
                {a.status === 'open' ? (
                  <Button
                    size='sm'
                    variant='outline'
                    onClick={() => setTarget(a)}
                  >
                    Dismiss
                  </Button>
                ) : (
                  <Badge variant='outline'>dismissed</Badge>
                )}
              </div>
              <p className='mt-2 text-sm tabular-nums'>
                {fmt(a.value, 3)} {a.metric} vs median {fmt(a.median, 3)}
                {a.z_score != null && ` · z = ${fmt(a.z_score, 2)}`}
                {a.pct_change != null &&
                  ` · ${a.pct_change > 0 ? '+' : ''}${fmt(a.pct_change * 100, 0)} %`}
              </p>
              <ul className='mt-1 list-disc pl-4 text-xs text-muted-foreground'>
                {a.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
              {a.status === 'dismissed' && (
                <p className='mt-1 text-xs'>
                  Dismissed by {a.dismissed_by}: {a.dismiss_reason}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={target !== null}
        onOpenChange={(open) => !open && setTarget(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Dismiss anomaly</DialogTitle>
            <DialogDescription>
              {target?.stream} {target?.period_start} – {target?.period_end}.
              The bill is not changed; the dismissal is recorded in the audit
              log.
            </DialogDescription>
          </DialogHeader>
          <div className='space-y-3'>
            <Field label='Reason'>
              <Textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder='e.g. extra shift for a large order'
              />
            </Field>
            <Field label='Your name'>
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
          </div>
          <DialogFooter>
            <Button variant='outline' onClick={() => setTarget(null)}>
              Cancel
            </Button>
            <Button
              onClick={() => void submit()}
              disabled={reason.trim().length < 3 || !name.trim()}
            >
              Dismiss
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Deadlines and notifications
// ---------------------------------------------------------------------

function DeadlinesSection({
  summary,
  notifications,
  onRead,
}: {
  summary: ComplianceSummary
  notifications: ComplianceNotification[]
  onRead: (id: number) => Promise<void>
}) {
  return (
    <Section
      icon={<CalendarClock className='size-4' />}
      title='Deadlines'
      description='Computed on request from the ledger and the CBAM calendar.'
    >
      <ul className='space-y-2'>
        {summary.deadlines.map((d, i) => (
          <li
            key={`${d.kind}-${i}`}
            className='flex items-start justify-between gap-3 rounded-lg border p-3'
          >
            <div>
              <p className='text-sm font-medium'>
                {d.title}
                {d.verify && (
                  <span className='ml-1 text-xs text-muted-foreground'>
                    (verify)
                  </span>
                )}
              </p>
              <p className='text-xs text-muted-foreground'>{d.detail}</p>
            </div>
            <div className='text-right'>
              <p
                className={cn(
                  'text-lg font-semibold tabular-nums',
                  d.level === 'critical' && 'text-destructive',
                  d.level === 'warning' && 'text-amber-700 dark:text-amber-300'
                )}
              >
                {d.days_left == null
                  ? '—'
                  : d.days_left < 0
                    ? `${-d.days_left} d overdue`
                    : `${d.days_left} d`}
              </p>
              <p className='text-xs text-muted-foreground'>
                {d.due_date ?? 'before next crossing shipment'}
              </p>
            </div>
          </li>
        ))}
      </ul>
      <div className='mt-4'>
        <p className='mb-2 flex items-center gap-2 text-sm font-medium'>
          <Bell className='size-4' /> Unread notifications (
          {notifications.length})
        </p>
        {notifications.length === 0 ? (
          <p className='text-xs text-muted-foreground'>Nothing new.</p>
        ) : (
          <ul className='max-h-64 space-y-1.5 overflow-y-auto pr-1'>
            {notifications.map((n) => (
              <li
                key={n.id}
                className='flex items-start justify-between gap-2 text-xs'
              >
                <span>
                  <LevelBadge level={n.level} /> {n.message}
                </span>
                <Button
                  size='sm'
                  variant='ghost'
                  onClick={() => void onRead(n.id)}
                >
                  Mark read
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------------
// Penalty simulator
// ---------------------------------------------------------------------

function PenaltySection({
  summary,
  workspaceId,
}: {
  summary: ComplianceSummary
  workspaceId: string
}) {
  const due = summary.liability.year_total.certificates
  const [pct, setPct] = useState(10)
  const [authorised, setAuthorised] = useState(true)
  const [result, setResult] = useState<PenaltyEstimate | null>(null)

  useEffect(() => {
    const timer = setTimeout(() => {
      estimatePenalty({
        workspace_id: workspaceId,
        year: summary.year,
        pct_not_surrendered: pct,
        authorised,
      })
        .then(setResult)
        .catch(() => setResult(null))
    }, 150)
    return () => clearTimeout(timer)
  }, [pct, authorised, workspaceId, summary.year, due])

  return (
    <Section
      icon={<Gavel className='size-4' />}
      title='Penalty exposure simulator'
      description={`Based on ${fmt(due, 1)} certificates due for ${summary.year} (liability above).`}
      action={<EstimateBadge />}
    >
      <div className='space-y-4'>
        <div>
          <div className='mb-1 flex justify-between text-sm'>
            <Label htmlFor='pct-slider'>Certificates not surrendered</Label>
            <span className='font-medium tabular-nums'>
              {authorised ? `${pct} %` : 'not used'}
            </span>
          </div>
          <input
            id='pct-slider'
            type='range'
            min={0}
            max={100}
            step={1}
            value={pct}
            onChange={(e) => setPct(Number(e.target.value))}
            disabled={!authorised}
            className='w-full accent-[var(--viz-1)] disabled:opacity-40'
          />
        </div>
        <label className='flex items-center gap-2 text-sm'>
          <Switch checked={authorised} onCheckedChange={setAuthorised} />
          Importer is an authorised CBAM declarant
        </label>
        {result && (
          <>
            <div className='grid grid-cols-2 gap-3'>
              <Stat
                label='Penalty'
                value={
                  result.penalty_min_eur === result.penalty_max_eur
                    ? eur(result.penalty_min_eur)
                    : `${eur(result.penalty_min_eur)}–${eur(result.penalty_max_eur)}`
                }
                sub={`€${fmt(result.rate_eur_per_t_min, 0)}${
                  result.rate_eur_per_t_max !== result.rate_eur_per_t_min
                    ? `–${fmt(result.rate_eur_per_t_max, 0)}`
                    : ''
                }/tCO₂e`}
              />
              {result.exempt_from_surrender ||
              result.certificates_still_owed == null ? (
                <div className='rounded-lg border border-dashed p-3 text-xs text-muted-foreground'>
                  <p className='font-medium text-foreground'>
                    No certificates still owed
                  </p>
                  <p className='mt-1'>
                    The penalty applies to all {fmt(result.tco2_not_covered, 1)}{' '}
                    tCO₂e embedded in the year&apos;s imports. Paying it
                    exempts the importer from the declaration and certificate
                    surrender for those imports (Art. 26(2a), verify).
                  </p>
                </div>
              ) : (
                <Stat
                  label='Certificates still owed'
                  value={fmt(result.certificates_still_owed, 1)}
                  sub={`cost ${eur(result.still_owed_cost_eur)} at €${fmt(result.certificate_price_eur, 2)}`}
                />
              )}
            </div>
            <ul className='list-disc space-y-0.5 pl-4 text-xs text-muted-foreground'>
              {result.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
            <p className='text-xs text-muted-foreground'>{result.disclaimer}</p>
          </>
        )}
      </div>
    </Section>
  )
}
