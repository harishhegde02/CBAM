import { useState, type FormEvent } from 'react'
import { useIsMutating, useMutation, useQuery } from '@tanstack/react-query'
import { createPortal, flushSync } from 'react-dom'
import { Link } from '@tanstack/react-router'
import { Main } from '@/components/layout/main'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { saveBlob, uploadDocument, getSectorCatalog, getSectorAssessment, saveSectorAssessment, type SectorInput, type SectorProfile, type SectorPassport, type SectorReport } from '@/lib/cbam-api'
import { useCbamStore } from '@/stores/cbam-store'
import { CbamTopBar } from '../components/cbam-top-bar'
import { PageHeader } from '../components/page-header'

const selectStyle = 'block w-full rounded-md border bg-background p-2'

export function SectorPage({ revise }: { revise?: number }) {
  const catalog = useQuery({ queryKey: ['sector-catalog'], queryFn: getSectorCatalog })
  const [sector, setSector] = useState('steel')
  const [savedId, setSavedId] = useState(0)
  const saved = useQuery({
    queryKey: ['sector-assessment', savedId],
    queryFn: () => getSectorAssessment(savedId),
    enabled: savedId > 0,
    retry: false,
  })
  const revision = useQuery({
    queryKey: ['sector-assessment', revise], queryFn: () => getSectorAssessment(revise!),
    enabled: !!revise, retry: false,
  })
  const activeSector = revision.data?.inputs.sector ?? sector
  const profile = catalog.data?.[activeSector]
  return <>
    <CbamTopBar />
    <Main>
      <PageHeader title='Sector assessments' description='Estimate emissions for a supported product using records attributed to that product and reporting period.' />
      {catalog.isError && <p role='alert'>Could not load sector profiles. <Button onClick={() => catalog.refetch()}>Retry</Button></p>}
      {catalog.isPending && <p>Loading sector profiles…</p>}
      {revise && revision.error && <p role='alert'>{revision.error.message}</p>}
      {revise && revision.isPending && <p>Loading assessment to revise…</p>}
      {profile && (!revise || revision.data) && <>
        <label className='mb-5 block max-w-sm'>Sector
          <select className={selectStyle} disabled={!!revise} value={activeSector} onChange={e => setSector(e.target.value)}>
            {Object.entries(catalog.data!).map(([key, item]) => <option key={key} value={key}>{item.name}</option>)}
          </select>
        </label>
        <AssessmentForm key={revise ?? sector} sector={activeSector} profile={profile} previous={revision.data?.inputs} />
      </>}
      <details className='mt-8 max-w-3xl rounded-lg border p-4'>
        <summary>Open a saved assessment</summary>
        <form className='my-3 flex items-end gap-3' onSubmit={event => {
          event.preventDefault()
          setSavedId(Number(new FormData(event.currentTarget).get('id')))
        }}>
          <label>Assessment number<Input name='id' type='number' min='1' step='1' required /></label>
          <Button type='submit'>Open</Button>
        </form>
        {saved.isError && <p role='alert'>{saved.error.message}</p>}
        {saved.data && catalog.data && <Report report={saved.data} profile={catalog.data[saved.data.inputs.sector]} />}
      </details>
    </Main>
  </>
}

function AssessmentForm({ sector, profile, previous }: { sector: string; profile: SectorProfile; previous?: SectorInput }) {
  const workspace = useCbamStore(state => state.workspace)
  const save = useMutation({ mutationFn: saveSectorAssessment })
  const uploading = useIsMutating({ mutationKey: ['sector-evidence'] }) > 0
  const power = sector === 'electricity'
  const [installation, setInstallation] = useState(previous?.installation ?? workspace.installation_id)
  const [start, setStart] = useState(previous?.start ?? workspace.reporting_start ?? '')
  const result = save.data
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (uploading || save.isPending) return
    const fields = new FormData(event.currentTarget)
    const read = (name: string) => String(fields.get(name) ?? '').trim()
    const records: SectorInput['records'] = {}
    for (const { key } of profile.components) {
      const evidence = read(key + '_source')
      records[key] = read(key + '_method') === 'activity'
        ? { quantity: Number(read(key + '_quantity')), quantity_unit: read(key + '_unit'),
            factor_per_unit: Number(read(key + '_factor')), evidence }
        : { value: Number(read(key)), evidence }
      records[key].basis = power ? 'default' : read(key + '_basis') as 'reported' | 'estimated' | 'default'
    }
    save.mutate({ sector, cn_code: read('product'), installation: read('installation'),
      start, end: read('end'), quantity: Number(read('quantity')), records })
  }
  return <form className='max-w-3xl space-y-5' onSubmit={submit} onChange={() => save.reset()}>
    <fieldset disabled={save.isPending} className='grid gap-4 sm:grid-cols-2'>
      <label>Installation ID<Input name='installation' value={installation} onChange={e => setInstallation(e.target.value)} maxLength={2000} required /></label>
      <label>Product and CN code<select defaultValue={previous?.cn_code} name='product' className={selectStyle}>
        {Object.entries(profile.products).map(([code, name]) => <option key={code} value={code}>{name} · {code}</option>)}
      </select></label>
      <label>Period start<Input type='date' value={start} onChange={e => setStart(e.target.value)} required /></label>
      <label>Period end<Input name='end' type='date' min={start} defaultValue={previous?.end ?? workspace.reporting_end} required /></label>
      <label>{power ? 'Imported electricity' : 'Product output'} ({profile.unit})
        <Input defaultValue={previous?.quantity} name='quantity' type='number' step='any' min='0' required />
      </label>
      {profile.components.map(c => <ComponentInput key={c.key} component={c} previous={previous?.records[c.key]} power={power} installation={installation.trim()} />)}
      <Button type='submit' disabled={save.isPending || uploading}>{save.isPending ? 'Saving…' : 'Calculate and save'}</Button>
    </fieldset>
    {save.isError && <p role='alert'>{save.error.message}</p>}
    {result && <Report report={result} profile={profile} />}
  </form>
}

function ComponentInput({ component: c, power, installation, previous }: {
  component: SectorProfile['components'][number]; power: boolean; installation: string; previous?: SectorInput['records'][string]
}) {
  const [source, setSource] = useState(previous?.evidence ?? '')
  const activity = previous && 'quantity' in previous ? previous : undefined
  const upload = useMutation({
    mutationKey: ['sector-evidence'],
    mutationFn: (file: File) => uploadDocument(file, installation),
    onSuccess: document => setSource(previous =>
      [previous, document.filename + ' (SHA-256 ' + document.document_hash + ')'].filter(Boolean).join(' · ')
    ),
  })
  const [method, setMethod] = useState(activity ? 'activity' : 'total')
  return <fieldset className='space-y-2 rounded-lg border p-4 sm:col-span-2'>
    <legend className='px-1 font-medium'>{c.label}</legend>
    <p className='text-sm text-muted-foreground'>{c.guidance}</p>
    {!power && <label className='block'>Evidence basis
      <select className={selectStyle} name={c.key + '_basis'} defaultValue={previous?.basis ?? ''} required>
        <option value='' disabled>Select evidence basis</option>
        <option value='reported'>Factory or supplier record</option>
        <option value='estimated'>Estimate</option><option value='default'>Default value</option>
      </select>
    </label>}
    <label className='block' hidden={power}>Input method
      <select className={selectStyle} name={c.key + '_method'} value={method} onChange={e => setMethod(e.target.value)}>
        <option value='total'>Recorded emissions total</option>
        <option value='activity'>Activity quantity × emission factor</option>
      </select>
    </label>
    {method === 'activity' ? <div className='grid gap-2 sm:grid-cols-3'>
      <label>Activity quantity<Input name={c.key + '_quantity'} defaultValue={activity?.quantity} type='number' min='0' step='any' required /></label>
      <label>Activity unit<Input name={c.key + '_unit'} defaultValue={activity?.quantity_unit} placeholder='e.g. MWh, GJ, t' maxLength={2000} required /></label>
      <label>tCO₂e per activity unit<Input name={c.key + '_factor'} defaultValue={activity?.factor_per_unit} type='number' min='0' step='any' required /></label>
    </div> : <label className='block'>Value ({c.unit})<Input name={c.key} defaultValue={previous && 'value' in previous ? previous.value : undefined} type='number' min='0' step='any' required /></label>}
    <label className='block'>Evidence and factor source, or reason for zero<Input name={c.key + '_source'} value={source} onChange={e => setSource(e.target.value)} maxLength={2000} required /></label>
    <label className='block text-sm'>Attach a supporting record
      <Input type='file' accept='.pdf,.png,.jpg,.jpeg,.csv,.xlsx' disabled={!installation || upload.isPending}
        onChange={event => {
          const file = event.target.files?.[0]
          if (file) upload.mutate(file)
          event.target.value = ''
        }} />
    </label>
    {upload.isPending && <p role='status'>Uploading record…</p>}
    {upload.isError && <p role='alert'>{upload.error.message}</p>}
  </fieldset>
}

export function Report({ report, profile, passport }: { report: SectorReport; profile: SectorProfile; passport?: SectorPassport }) {
  const [printing, setPrinting] = useState(false)
  const { inputs, result } = report
  const format = (value: number) => value.toLocaleString(undefined, { maximumSignificantDigits: 6 })
  const content = <>
    <h2 className='font-semibold'>{passport ? 'Emissions passport v' + passport.version_number + ' · ' + passport.status : report.status} · Assessment {report.id}</h2>
    <p>{inputs.installation} · {profile.name} · {profile.products[inputs.cn_code]} · CN {inputs.cn_code} · {inputs.start} to {inputs.end}</p>
    <p>{format(inputs.quantity)} {result.quantity_unit} · {format(result.total_tco2e)} tCO₂e total · {format(result.intensity)} {result.intensity_unit}</p>
    <table className='w-full text-left text-sm'>
      <caption className='sr-only'>Contributions and evidence</caption>
      <thead><tr><th>Component</th><th>tCO₂e</th><th>Share</th><th>Basis</th><th>Evidence</th></tr></thead>
      <tbody>{profile.components.map(c => <tr key={c.key}>
        <td>{c.label}</td><td>{format(result.contributions[c.key])}</td><td>{result.total_tco2e > 0 ? Math.round(100 * result.contributions[c.key] / result.total_tco2e) + '%' : '—'}</td><td>{inputs.sector === 'electricity' ? 'default' : inputs.records[c.key].basis ?? 'unspecified'}</td><td>{inputs.records[c.key].evidence}</td>
      </tr>)}</tbody>
    </table>
    {passport && <div className='space-y-1 text-sm'>
      <p>{passport.status_wording}</p>
      <p className='break-all'>Input SHA-256 · {passport.input_hash}</p>
      {passport.history.map(h => <p key={h.id}>{h.timestamp} · {h.to} · {h.actor} ({h.role}) · {h.note}
        {h.extra && ' · ' + Object.entries(h.extra).map(([k, v]) => k + ' = ' + String(v)).join(', ')}</p>)}
    </div>}
  </>
  return <section aria-live='polite' className='space-y-3 rounded-lg border p-4'>
    {content}
    <nav className='flex flex-wrap gap-4'>
      {passport && <Link className='underline' to='/sectors' search={{ revise: report.id }}>Revise assessment</Link>}
      {!passport && <Link className='underline' to='/passport' search={{ assessment: report.id }}>Open emissions passport</Link>}
      <Link className='underline' to='/supply-chain' search={{ assessment: report.id }}>Open supply chain risk map</Link>
    </nav>
    {passport && <Button type='button' variant='outline' onClick={() => {
      const rows = [['Assessment', 'Version', 'CN code', 'Component', 'Input', 'Unit', 'Factor per unit', 'Contribution (tCO2e)', 'Basis', 'Evidence']]
      for (const component of profile.components) {
        const record = inputs.records[component.key]
        rows.push([String(report.id), String(passport.version_number), inputs.cn_code, component.label,
          String('value' in record ? record.value : record.quantity), 'value' in record ? component.unit : record.quantity_unit,
          'value' in record ? '' : String(record.factor_per_unit), String(result.contributions[component.key]),
          inputs.sector === 'electricity' ? 'default' : record.basis ?? 'unspecified', record.evidence])
      }
      const cell = (v: string) => '"' + (/^[\s]*[=+@-]/.test(v) ? "'" : '') + v.replace(/"/g, '""') + '"'
      saveBlob(new Blob([rows.map(row => row.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }),
        'cbam-evidence-' + report.id + '.csv')
    }}>Download evidence ledger</Button>}
    <Button type='button' variant='outline' onClick={() => {
      flushSync(() => setPrinting(true))
      window.addEventListener('afterprint', () => setPrinting(false), { once: true })
      window.print()
    }}>Print or save PDF</Button>{' '}
    {printing && createPortal(<article id='sector-print-report' className='hidden print:block'>
      <style>{'@media print { body > :not(#sector-print-report) { display:none !important } #sector-print-report { display:block; color:black; background:white } }'}</style>
      <h1>{passport ? 'CBAM emissions passport' : 'CBAM sector emissions assessment'}</h1>
      {content}
    </article>, document.body)}
    <a className='underline' download={'cbam-' + inputs.sector + '-' + report.id + '.json'}
       href={'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(passport ? { ...report, status: passport.status, passport } : report, null, 2))}>Download assessment and evidence references</a>
  </section>
}
