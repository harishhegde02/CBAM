import type { SectorProfile, SectorReport } from '@/lib/cbam-api'

const productionStages: Record<string, string> = {
  steel: 'Steel conversion and finishing',
  aluminium: 'Metal production and casting',
  cement: 'Kiln and process emissions',
  fertilisers: 'Chemical production',
  hydrogen: 'Hydrogen production',
}

export function assessmentStages(report: SectorReport, profile: SectorProfile) {
  const { inputs, result } = report
  const labels: Record<string, string> = {
    precursor: 'Upstream materials', indirect: 'Purchased electricity',
    direct: productionStages[inputs.sector] ?? 'On-site production',
    pfc: 'PFC releases', n2o: 'Nitrous oxide releases', power_factor: 'Electricity generation',
  }
  const order = ['precursor', 'indirect', 'direct', 'pfc', 'n2o', 'power_factor']
  return order.flatMap(key => {
    const component = profile.components.find(c => c.key === key)
    if (!component) return []
    const record = inputs.records[key]
    const basis = key === 'power_factor' ? 'default' : record?.basis
    const total = result.contributions[key]
    const share = result.total_tco2e > 0 ? 100 * total / result.total_tco2e : 0
    const evidence = record?.evidence?.trim()
    const basisPenalty = basis === 'reported' ? 0 : 25
    const score = Math.min(100, Math.round(share * 0.6 + basisPenalty + (evidence ? 0 : 15)))
    const level = score >= 75 ? 'Extreme' : score >= 55 ? 'High' : score >= 30 ? 'Medium' : 'Low'
    const action = !evidence ? 'Supply a source reference for this contribution.'
      : !basis ? 'Classify the evidence basis when preparing the next assessment.'
      : basis === 'default' ? 'Check the factor source, period and applicability.'
      : basis === 'estimated' ? 'Check whether a measured value is available.'
      : 'Check the referenced record and the amount attributed to this product.'
    return [{ key, name: labels[key], label: component.label, total, share, score, level, action,
      basis: basis ?? 'unspecified', evidence, record }]
  })
}
