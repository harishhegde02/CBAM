import { useState } from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Main } from '@/components/layout/main'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useCbamStore } from '@/stores/cbam-store'
import { getSectorAssessment, getSectorCatalog, getSectorPassport, listSectorAssessments, reviewSectorPassport, type SectorProfile, type SectorReport } from '@/lib/cbam-api'
import { CbamTopBar } from '../components/cbam-top-bar'
import { PageHeader } from '../components/page-header'
import { StatusWorkflow } from '../components/status-workflow'
import { Report } from './index'
import { assessmentStages } from './risk'

type Destination = '/passport' | '/supply-chain'

export function AssessmentPicker({ to }: { to: Destination }) {
  const navigate = useNavigate()
  const installation = useCbamStore(s => s.workspace.installation_id)
  const [lookup, setLookup] = useState('')
  const list = useQuery({ queryKey: ['installation-assessments', lookup], queryFn: () => listSectorAssessments(lookup), enabled: !!lookup })
  return <details className='mb-4 rounded-lg border p-3'>
    <summary className='cursor-pointer font-medium'>Choose a saved sector assessment</summary>
    <div className='mt-3 flex flex-wrap items-end gap-4'>
      <form className='flex items-end gap-2' onSubmit={e => {
        e.preventDefault()
        const assessment = Number(new FormData(e.currentTarget).get('id'))
        void navigate({ to, search: { assessment } })
      }}>
        <label>Assessment number<Input name='id' type='number' min='1' required /></label>
        <Button>Open</Button>
      </form>
      <form className='flex items-end gap-2' onSubmit={e => {
        e.preventDefault()
        setLookup(String(new FormData(e.currentTarget).get('installation')).trim())
      }}>
        <label>Installation ID<Input name='installation' defaultValue={installation} required /></label>
        <Button variant='outline'>Find assessments</Button>
      </form>
      <Link className='underline' to='/sectors'>Create assessment</Link>
    </div>
    {list.isFetching && <p role='status'>Finding assessments…</p>}
    {list.error && <p role='alert'>{list.error.message}</p>}
    {list.data?.length === 0 && <p>No saved assessments for this installation.</p>}
    {list.data?.map(a => <p key={a.id}><Link className='underline' to={to} search={{ assessment: a.id }}>
      #{a.id} · {a.sector} · CN {a.cn_code} · {a.start} to {a.end}
    </Link></p>)}
  </details>
}

function RiskMap({ report, profile, preview = false }: { report: SectorReport; profile: SectorProfile; preview?: boolean }) {
  const stages = assessmentStages(report, profile)
  const [selected, select] = useState(() => stages.reduce((a, b) => a.score >= b.score ? a : b).key)
  const stage = stages.find(s => s.key === selected)!
  return <section className='space-y-4'>
    <p>Review priority combines emissions share (up to 60 points), estimated, default or unspecified basis (25), and a missing reference (15). Each contribution is counted once.</p>
    <div className='grid gap-3 sm:grid-cols-2 xl:grid-cols-4'>
      {stages.map(s => <button key={s.key} onClick={() => select(s.key)} aria-pressed={s.key === selected}
        className='space-y-2 rounded-lg border p-4 text-left aria-pressed:border-primary'>
        <strong>{s.name}</strong>
        <span className='block'>{s.total.toLocaleString()} tCO₂e · {s.share.toFixed(1)}%</span>
        <progress className='w-full' value={s.share} max={100} aria-label='Share of embedded emissions' />
        <span className='block'>{s.level} priority · {s.score}/100</span>
      </button>)}
    </div>
    <article className='space-y-2 rounded-lg border p-4'>
      <h2 className='font-semibold'>Bottleneck inspector · {stage.name}</h2>
      <p>{stage.label} · Evidence basis: {stage.basis}</p>
      <p>{stage.evidence || 'Missing evidence reference'}</p>
      <p>{stage.action}</p>
      {preview ? <Link className='underline' to='/sectors'>Create an assessment with your records</Link> : <div className='flex gap-4'>
        <Link className='underline' to='/sectors' search={{ revise: report.id }}>Revise evidence</Link>
        <Link className='underline' to='/passport' search={{ assessment: report.id }}>Review this passport</Link>
      </div>}
    </article>
  </section>
}

export function SectorMapPreview() {
  const [sector, setSector] = useState('steel')
  const [open, setOpen] = useState(false)
  const catalog = useQuery({ queryKey: ['sector-catalog'], queryFn: getSectorCatalog, enabled: open })
  const profile = catalog.data?.[sector]
  return <details className='mb-4 rounded-lg border p-3' onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className='cursor-pointer font-medium'>Preview a sector risk map</summary>
    {open && <>
      {catalog.isPending && <p>Loading sectors…</p>}
      {catalog.error && <p role='alert'>{catalog.error.message}</p>}
      {profile && <>
        <label className='my-3 block'>Example sector
          <select className='ms-2 rounded border p-1' value={sector} onChange={e => setSector(e.target.value)}>
            {Object.entries(catalog.data!).map(([key, p]) => <option key={key} value={key}>{p.name}</option>)}
          </select>
        </label>
        <p className='mb-3 text-sm text-muted-foreground'>Illustrative inputs for 100 {profile.unit}. These figures demonstrate the map and do not represent industry averages.</p>
        <RiskMap key={sector} profile={profile} report={exampleReport(sector, profile)} preview />
      </>}
    </>}
  </details>
}

function exampleReport(sector: string, profile: SectorProfile): SectorReport {
  const amounts: Record<string, number> = { direct: 30, precursor: 20, indirect: 10, pfc: 5, n2o: 5, power_factor: 0.4 }
  const records: SectorReport['inputs']['records'] = {}
  const contributions: Record<string, number> = {}
  for (const { key } of profile.components) {
    const value = amounts[key]
    records[key] = { value, evidence: 'Illustrative record', basis: key === 'precursor' ? 'estimated' : 'reported' }
    if (key === 'power_factor') records[key].basis = 'default'
    contributions[key] = key === 'power_factor' ? value * 100 : value
  }
  const total = Object.values(contributions).reduce((a, b) => a + b, 0)
  return { id: 0, status: 'Example', inputs: { sector, installation: 'Example', cn_code: Object.keys(profile.products)[0],
    start: '', end: '', quantity: 100, records },
    result: { contributions, total_tco2e: total, quantity_unit: profile.unit, intensity: total / 100, intensity_unit: 'tCO2e/' + profile.unit } }
}

function SectorPassportView({ report, profile }: { report: SectorReport; profile: SectorProfile }) {
  const version = useQuery({ queryKey: ['sector-passport', report.id], queryFn: () => getSectorPassport(report.id) })
  if (version.error) return <p role='alert'>{version.error.message}</p>
  if (!version.data) return <p>Loading passport…</p>
  const passport = version.data
  return <>
    <nav aria-label='Passport versions' className='mb-4 flex flex-wrap gap-3'>
      {passport.versions.map((id, i) => <Link key={id} className='underline' to='/passport'
        aria-current={id === report.id ? 'page' : undefined} search={{ assessment: id }}>Version {i + 1}</Link>)}
    </nav>
    <Report report={report} profile={profile} passport={passport} />
    <StatusWorkflow workspaceId={report.inputs.installation} passport={passport} history={passport.history}
      onTransition={body => reviewSectorPassport(report.id, body)} onChanged={() => void version.refetch()} />
  </>
}

export function AssessmentView({ id, to }: { id: number; to: Destination }) {
  const report = useQuery({ queryKey: ['sector-assessment', id], queryFn: () => getSectorAssessment(id), retry: false })
  const catalog = useQuery({ queryKey: ['sector-catalog'], queryFn: getSectorCatalog })
  const data = report.data
  const profile = data && catalog.data?.[data.inputs.sector]
  const error = report.error ?? catalog.error
  return <><CbamTopBar /><Main>
    <AssessmentPicker to={to} />
    <PageHeader title={to === '/passport' ? 'Emissions passport' : 'Supply chain risk map'}
      description={data && profile ? profile.name + ' · ' + data.inputs.installation + ' · CN ' + data.inputs.cn_code + ' · Assessment ' + id : undefined} />
    {error ? <p role='alert'>{error.message}</p> : data && profile ?
      (to === '/passport' ? <SectorPassportView key={id} report={data} profile={profile} /> : <RiskMap key={id} report={data} profile={profile} />)
      : <p role='status'>Loading assessment…</p>}
    <Link className='mt-5 block underline' to={to} search={{}}>Open steel fastener workspace</Link>
  </Main></>
}
