export type Decision = 'Blocked' | 'Pre-existing fault' | 'Needs review' |
  'Inconclusive' | 'Intended change' | 'No violation found'

export type OutcomeStatus = 'pass' | 'fail' | 'warn' | 'pending'

export type Waiver = { owner: string; reason: string; expires: string }

export interface Step {
  title: string
  request: string
  oldResponse: string
  newResponse: string
  source: string
  code: string
}

export interface Finding {
  id: string
  repository: string
  pullRequest: number
  synthetic: boolean
  decision: Decision
  summary: string
  outcome: string
  consumer: string
  selection: string
  basket: number
  previous: { method: string; fee: number; status: OutcomeStatus }
  candidate: { method: string; fee: number; status: OutcomeStatus }
  failed: number
  repeats: number
  steps: Step[]
  firstDifference: number
  rules: { id: number; name: string; result: 'failed' | 'untested' }[]
  approver: string
  control: string
  existing: string
  proposal: { explanation: string; source: string; before: string; after: string }
  waiver?: Waiver
}

export interface FindingData {
  read: (signal: AbortSignal) => Promise<Finding | null>
  replay: (finding: Finding) => Promise<Finding>
  markIntended: (finding: Finding, waiver: Waiver) => Promise<Finding>
}

const example: Finding = {
  id: 'checkout-a-standard',
  repository: 'storefront / checkout-api',
  pullRequest: 42,
  synthetic: true,
  decision: 'Blocked',
  summary: 'standard delivery became express',
  outcome: 'Checkout A charged ₹100 extra. Rules 1 and 2 failed in 2 of 2 runs.',
  consumer: 'Checkout A',
  selection: 'Shopper selected standard delivery',
  basket: 1000,
  previous: { method: 'Standard', fee: 50, status: 'pass' },
  candidate: { method: 'Express', fee: 150, status: 'fail' },
  failed: 2,
  repeats: 2,
  firstDifference: 2,
  steps: [
    {
      title: 'Shopper selects standard delivery',
      request: 'POST /checkout/selection\n{ "delivery": "standard" }',
      oldResponse: '{ "selected": "standard" }',
      newResponse: '{ "selected": "standard" }',
      source: 'checkout/selection.ts:12',
      code: 'cart.delivery = selection.delivery'
    },
    {
      title: 'Checkout requests a shipping quote',
      request: 'POST /shipping/quote\n{ "basket": 1000 }',
      oldResponse: 'Request sent without a delivery method.',
      newResponse: 'Request sent without a delivery method.',
      source: 'checkout/quote.ts:28',
      code: 'quote({ basket: cart.total })'
    },
    {
      title: 'Shipping provider returns a quote',
      request: 'POST /shipping/quote\n{ "basket": 1000 }',
      oldResponse: '{ "method": "standard", "fee": 50 }',
      newResponse: '{ "method": "express", "fee": 150 }',
      source: 'shipping/provider.ts:17',
      code: 'const method = input.method ?? "express"'
    },
    {
      title: 'Checkout calculates the order total',
      request: 'POST /checkout/total\n{ "basket": 1000, "includeShipping": true }',
      oldResponse: '{ "total": 1050, "currency": "INR" }',
      newResponse: '{ "total": 1150, "currency": "INR" }',
      source: 'checkout/total.ts:34',
      code: 'return cart.total + shipping.fee'
    }
  ],
  rules: [
    { id: 1, name: 'Delivered method matches the shopper’s selection.', result: 'failed' },
    { id: 2, name: 'Total matches the price list for the selected method.', result: 'failed' },
    { id: 3, name: 'One submit creates one order and one charge.', result: 'untested' }
  ],
  approver: 'Checkout team',
  control: 'Checkout B sent the selected method. Both providers returned standard at ₹1,050.',
  existing: 'Checkout A also ignored an express selection on the old provider and delivered standard.',
  proposal: {
    explanation: 'Send the selected method so the provider won’t use its default.',
    source: 'checkout/quote.ts:28',
    before: 'quote({ basket: cart.total })',
    after: 'quote({ basket: cart.total, method: cart.delivery })'
  }
}

export function localDate() {
  const now = new Date()
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0')].join('-')
}

export function isValidIsoDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const [y, m, d] = value.split('-').map(Number)
  const parsed = new Date(y, m - 1, d)
  return parsed.getFullYear() === y && parsed.getMonth() === m - 1 && parsed.getDate() === d
}

function parseWaiver(raw: string): Waiver | null {
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return null
    const { owner, reason, expires } = parsed as Partial<Record<keyof Waiver, unknown>>
    if (typeof owner !== 'string' || !owner.trim()) return null
    if (typeof reason !== 'string' || !reason.trim()) return null
    if (typeof expires !== 'string' || !isValidIsoDate(expires)) return null
    return { owner: owner.trim(), reason: reason.trim(), expires }
  } catch {
    return null
  }
}

export class WaiverValidationError extends Error {}

// Only this adapter knows about the demo fixture. Waivers stay in the current tab.
const waiverKey = 'impacttrace.demo.' + example.id
function readExample(): Finding {
  try {
    const stored = sessionStorage.getItem(waiverKey)
    if (!stored) return example
    const waiver = parseWaiver(stored)
    if (!waiver || waiver.expires < localDate()) {
      sessionStorage.removeItem(waiverKey)
      return example
    }
    return { ...example, waiver, decision: 'Intended change' }
  } catch {
    return example
  }
}

export const findingData: FindingData = {
  async read(signal) {
    signal.throwIfAborted()
    return readExample()
  },
  async replay() {
    await new Promise(resolve => setTimeout(resolve, 650))
    return readExample()
  },
  async markIntended(finding, waiver) {
    const owner = waiver.owner.trim()
    const reason = waiver.reason.trim()
    const expires = waiver.expires.trim()
    if (finding.id !== example.id || !owner || !reason ||
        !isValidIsoDate(expires) || expires < localDate()) {
      throw new WaiverValidationError('Enter an owner, a reason and a current expiry date.')
    }
    sessionStorage.setItem(waiverKey, JSON.stringify({ owner, reason, expires }))
    return readExample()
  }
}
