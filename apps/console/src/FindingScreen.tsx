import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  ArrowRight, ChevronDown, CircleAlert, CircleCheck, CircleDashed,
  CircleMinus, CircleX, Clock3, Flag, FlaskConical, GitBranch, Github, GitPullRequest,
  OctagonX, RotateCcw, ShieldCheck, Sparkles, TriangleAlert, X
} from 'lucide-react'
import {
  isValidIsoDate, localDate, WaiverValidationError,
  type Finding, type FindingData, type OutcomeStatus, type Step, type Waiver
} from './finding'

const rupees = (amount: number) => '₹' + amount.toLocaleString('en-IN')
const outcomeMeta: Record<OutcomeStatus, { label: string; Icon: typeof CircleCheck }> = {
  pass: { label: 'Pass', Icon: CircleCheck },
  fail: { label: 'Fail', Icon: CircleX },
  warn: { label: 'Warning', Icon: TriangleAlert },
  pending: { label: 'Not run yet', Icon: Clock3 }
}
const formatRuleList = (ids: number[]) => {
  if (ids.length === 0) return 'no listed rules'
  if (ids.length === 1) return 'rule ' + ids[0]
  return 'rules ' + ids.slice(0, -1).join(', ') + ' and ' + ids[ids.length - 1]
}
const decisions = {
  'Blocked': [OctagonX, 'fail'],
  'Needs review': [CircleAlert, 'warn'],
  'Inconclusive': [CircleAlert, 'warn'],
  'Pre-existing fault': [TriangleAlert, 'warn'],
  'Intended change': [Flag, 'warn'],
  'No violation found': [CircleCheck, 'pass']
} as const

function Header({ finding }: { finding?: Finding }) {
  return <header className="border-b border-line">
    <div className="frame header-row flex items-center">
      <div className="brand flex items-center gap-2">
        <span className="logo"><GitBranch size={22} strokeWidth={2.4} /></span>
        <span>ImpactTrace <span className="text-primary">AI</span></span>
      </div>
      {finding && <div className="repo flex items-center gap-2 text-secondary">
        <Github size={17} />{finding.repository}
        <span className="pr inline-flex items-center gap-1"><GitPullRequest size={15} /> PR #{finding.pullRequest}</span>
      </div>}
      {finding?.synthetic && <span className="demo inline-flex items-center gap-1.5"><FlaskConical size={15} />Synthetic data</span>}
    </div>
  </header>
}

function Verdict({ finding: f }: { finding: Finding }) {
  const [Icon, tone] = decisions[f.decision]
  return <section className={'verdict ' + tone} aria-labelledby="verdict">
    <Icon size={29} strokeWidth={2.1} />
    <div>
      <h1 id="verdict"><span>{f.decision}:</span> {f.summary}</h1>
      <p>{f.waiver
        ? 'Demo waiver by ' + f.waiver.owner + ' through ' + f.waiver.expires + ' · ' + f.waiver.reason
        : f.outcome}</p>
    </div>
  </section>
}

function Comparison({ finding: f }: { finding: Finding }) {
  const prev = outcomeMeta[f.previous.status]
  const cand = outcomeMeta[f.candidate.status]
  const feeDelta = f.candidate.fee - f.previous.fee
  return <section aria-labelledby="comparison">
    <div className="comparison-title flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <h2 id="comparison">{f.consumer}</h2>
      <span>{f.selection}</span>
    </div>
    <div className="providers grid md:grid-cols-3">
      {([['Old provider', f.previous, prev.label, prev.Icon, f.previous.status, 0],
         ['New provider', f.candidate, cand.label, cand.Icon, f.candidate.status, feeDelta],
         ['With fix', null, 'Not run yet', Clock3, 'pending', 0]] as const).map(
          ([name, value, status, Icon, tone, delta]) =>
            <article className={'provider ' + tone} key={name}>
              <div className="flex items-center justify-between gap-2">
                <h3>{name}</h3>
                <span className="badge"><Icon size={15} />{status}</span>
              </div>
              {value ? <>
                <div className="amount flex items-center gap-3">
                  {rupees(f.basket + value.fee)}
                  {delta !== 0 && <span className="delta">{delta > 0 ? '+' : '-'}{rupees(Math.abs(delta))}</span>}
                </div>
                <div className="breakdown">{rupees(f.basket)} basket + {rupees(value.fee)} {value.method.toLowerCase()} delivery</div>
              </> : <div className="pending-copy">
                <div className="amount">—</div>
                <div className="breakdown">Awaiting fix verification</div>
              </div>}
            </article>
         )}
    </div>
  </section>
}

function Evidence({ step }: { step: Step }) {
  const [view, setView] = useState('Response')
  return <div className="evidence">
    <div className="choices flex gap-1" role="group" aria-label={'Inspect ' + step.title}>
      {['Request','Response','Code line'].map(label =>
        <button type="button" key={label} aria-pressed={view === label} onClick={() => setView(label)}>{label}</button>
      )}
    </div>
    {view === 'Response' && <div className="code-block">
      <div><span>Old</span><code>{step.oldResponse}</code></div>
      <div><span>New</span><code>{step.newResponse}</code></div>
    </div>}
    {view === 'Request' && <pre>{step.request}</pre>}
    {view === 'Code line' && <pre><span className="text-secondary">{step.source}</span>{'\n'}{step.code}</pre>}
  </div>
}

function Trace({ finding: f }: { finding: Finding }) {
  const [open, setOpen] = useState<number | null>(f.firstDifference)
  return <section aria-labelledby="trace">
    <h2 id="trace">Where it first differs</h2>
    <ol className="steps">
      {f.steps.map((step, index) => {
        const first = index === f.firstDifference
        const expanded = open === index
        const Icon = first ? CircleX : index < f.firstDifference ? CircleCheck : CircleMinus
        return <li key={step.title} className={first ? 'divergent' : ''}>
          <button type="button" className="step" aria-expanded={expanded} aria-controls={'step-' + index}
            onClick={() => setOpen(expanded ? null : index)}>
            <Icon size={20} className={first ? 'text-fail' : index < f.firstDifference ? 'text-pass' : 'text-secondary'} />
            <span>{index < f.firstDifference && <span className="sr-only">Matched. </span>}{step.title}</span>
            {first && <span className="difference">First difference</span>}
            <ChevronDown size={17} className="chevron" />
          </button>
          <div id={'step-' + index} hidden={!expanded}>{expanded && <Evidence step={step} />}</div>
        </li>
      })}
    </ol>
  </section>
}

function Trust({ finding: f }: { finding: Finding }) {
  return <section aria-labelledby="trust">
    <h2 id="trust">Why trust this</h2>
    <div className="trust">
      <div className="trust-item">
        <ShieldCheck size={19} />
        <div>
          <h3>Approved rules</h3>
          <p>Approved by {f.approver} · Verdict from the rule evaluator</p>
          <ol className="rules">
            {f.rules.map(rule => <li key={rule.id}>
              {rule.result === 'failed' ? <CircleX size={16} className="text-fail" /> : <CircleDashed size={16} />}
              <span><strong>R{rule.id}</strong> {rule.name} <b className={rule.result === 'failed' ? 'text-fail' : 'text-secondary'}>
                {rule.result === 'failed' ? 'Failed' : 'Not tested'}
              </b></span>
            </li>)}
          </ol>
        </div>
      </div>
      <div className="trust-item"><CircleCheck size={18} className="text-pass" />
        <div><h3>Control passed</h3><p>{f.control}</p></div>
      </div>
      <div className="trust-item"><TriangleAlert size={18} className="text-warn" />
        <div><h3>Pre-existing fault</h3><p>{f.existing}</p></div>
      </div>
    </div>
  </section>
}

function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const dialog = ref.current!
    const trigger = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true })
    }
  }, [])
  return <dialog ref={ref} onCancel={close} aria-labelledby={titleId}>
    <div className="flex justify-between items-center gap-2">
      <h2 id={titleId}>{title}</h2>
      <button type="button" aria-label="Close" className="close" onClick={close}><X size={21} /></button>
    </div>
    {children}
  </dialog>
}

function Actions({ finding, data, update }: { finding: Finding; data: FindingData; update: (value: Finding) => void }) {
  const [modal, setModal] = useState<'review' | 'waiver' | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const close = () => { setModal(null); setError('') }
  const proposal = finding.proposal
  async function run(waiver?: Waiver) {
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const result = waiver ? await data.markIntended(finding, waiver) : await data.replay(finding)
      update(result)
      close()
      if (waiver) {
        setNotice('Demo waiver saved in this tab.')
      } else {
        const failedRuleIds = result.rules.filter(r => r.result === 'failed').map(r => r.id)
        setNotice('Demo replay complete. ' + result.failed + ' of ' + result.repeats + ' runs failed ' + formatRuleList(failedRuleIds) + '.')
      }
    } catch (err) {
      setError(err instanceof WaiverValidationError
        ? err.message
        : 'System error. Could not save this action. Try again.')
    } finally {
      setBusy(false)
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const owner = String(form.get('owner') ?? '').trim()
    const reason = String(form.get('reason') ?? '').trim()
    const expires = String(form.get('expires') ?? '').trim()
    if (!owner) {
      setError('Enter an owner for this waiver.')
      event.currentTarget.querySelector<HTMLInputElement>('input[name="owner"]')?.focus()
      return
    }
    if (!reason) {
      setError('Enter a reason for this waiver.')
      event.currentTarget.querySelector<HTMLTextAreaElement>('textarea[name="reason"]')?.focus()
      return
    }
    if (!isValidIsoDate(expires) || expires < localDate()) {
      setError('Choose today or a future expiry date.')
      event.currentTarget.querySelector<HTMLInputElement>('input[name="expires"]')?.focus()
      return
    }
    void run({ owner, reason, expires })
  }
  return <>
    <footer>
      <div className="frame action-row">
        <button type="button" className="action primary" onClick={() => setModal('review')}><span>Review proposed fix</span><ArrowRight size={18}/></button>
        <button type="button" className="action" disabled={busy} aria-busy={busy && !modal} onClick={() => run()}><RotateCcw size={16}/>{busy && !modal ? 'Running…' : 'Replay this case'}</button>
        <button type="button" className="action" disabled={busy} onClick={() => setModal('waiver')}><Flag size={16}/>{finding.waiver ? 'Edit waiver' : 'Mark as intended'}</button>
      </div>
      <div className="frame notice" role="status">{notice || (!modal && error)}</div>
    </footer>
    {modal === 'review' && <Modal title="Review proposed fix" close={close}>
      <div className="proposal-label"><Sparkles size={16} />AI suggestion · Not verified</div>
      <p>{proposal.explanation}</p>
      <div className="diff"><code>{proposal.source}</code>
        <pre className="removed">- {proposal.before}</pre>
        <pre className="added">+ {proposal.after}</pre>
      </div>
      <p>Check both delivery selections, checkout B and one order and charge per submission before merging.</p>
      <button type="button" className="action primary" onClick={close}>Back to finding</button>
    </Modal>}
    {modal === 'waiver' && <Modal title="Mark as intended" close={close}>
      <p>Record a temporary waiver for this synthetic case. The failed observations remain visible.</p>
      <form onSubmit={submit} noValidate>
        <label>Owner<input name="owner" required defaultValue={finding.waiver?.owner} /></label>
        <label>Reason<textarea name="reason" required defaultValue={finding.waiver?.reason} /></label>
        <label>Expiry date<input name="expires" type="date" min={localDate()} required defaultValue={finding.waiver?.expires} /></label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy} className="action primary">Save demo waiver</button>
      </form>
    </Modal>}
  </>
}

export function FindingScreen({ data }: { data: FindingData }) {
  const [finding, setFinding] = useState<Finding | null>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    data.read(controller.signal).then(result => {
      if (!controller.signal.aborted) setFinding(result)
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [data])
  if (!finding) return <main className="frame py-12" role="status">
    {failed ? 'System error. Reload to retry.' : finding === null ? 'No finding to display.' : 'Loading finding…'}
  </main>
  return <>
    <a className="skip" href="#main">Skip to finding</a>
    <Header finding={finding}/>
    <main id="main" className="frame">
      <Verdict finding={finding}/>
      <Comparison finding={finding}/>
      <div className="details grid gap-8">
        <div>
          <Trace finding={finding}/>
          <aside className="suggestion">
            <Sparkles size={18} />
            <div><h3>AI suggestion</h3><p>{finding.proposal.explanation}</p></div>
          </aside>
        </div>
        <Trust finding={finding}/>
      </div>
    </main>
    <Actions data={data} finding={finding} update={setFinding}/>
  </>
}
