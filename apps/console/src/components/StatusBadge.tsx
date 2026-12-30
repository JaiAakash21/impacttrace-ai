import {
  Ban, CircleAlert, CircleCheck, CircleDashed, CircleX,
  Clock3, Flag, LoaderCircle, OctagonX, TriangleAlert,
} from 'lucide-react'

const META: Record<string, { label: string; tone: 'fail' | 'pass' | 'warn' | 'pending' | 'info'; Icon: typeof CircleCheck }> = {
  block: { label: 'Blocked', tone: 'fail', Icon: OctagonX },
  blocked: { label: 'Blocked', tone: 'fail', Icon: OctagonX },
  regression: { label: 'Regression', tone: 'fail', Icon: CircleX },
  fail: { label: 'Fail', tone: 'fail', Icon: CircleX },
  failed: { label: 'Failed', tone: 'fail', Icon: CircleX },
  system_error: { label: 'System error', tone: 'fail', Icon: OctagonX },
  hold: { label: 'Inconclusive', tone: 'warn', Icon: CircleAlert },
  inconclusive: { label: 'Inconclusive', tone: 'warn', Icon: CircleAlert },
  needs_review: { label: 'Needs review', tone: 'warn', Icon: CircleAlert },
  pre_existing: { label: 'Pre-existing fault', tone: 'warn', Icon: TriangleAlert },
  baseline_fault: { label: 'Baseline fault', tone: 'warn', Icon: TriangleAlert },
  intended_change: { label: 'Intended change', tone: 'warn', Icon: Flag },
  pass_with_advisories: { label: 'Pass with advisories', tone: 'warn', Icon: TriangleAlert },
  pass: { label: 'No violation found', tone: 'pass', Icon: CircleCheck },
  passed: { label: 'Passed', tone: 'pass', Icon: CircleCheck },
  completed: { label: 'Completed', tone: 'pass', Icon: CircleCheck },
  approved: { label: 'Approved', tone: 'pass', Icon: CircleCheck },
  running: { label: 'Running', tone: 'info', Icon: LoaderCircle },
  queued: { label: 'Queued', tone: 'pending', Icon: Clock3 },
  discovery: { label: 'Discovery', tone: 'info', Icon: LoaderCircle },
  impact_mapping: { label: 'Impact mapping', tone: 'info', Icon: LoaderCircle },
  probe_design: { label: 'Probe design', tone: 'info', Icon: LoaderCircle },
  replay: { label: 'Replaying', tone: 'info', Icon: LoaderCircle },
  evaluation: { label: 'Evaluating', tone: 'info', Icon: LoaderCircle },
  confirmation: { label: 'Confirming', tone: 'info', Icon: LoaderCircle },
  reporting: { label: 'Reporting', tone: 'info', Icon: LoaderCircle },
  pending: { label: 'Pending', tone: 'pending', Icon: Clock3 },
  not_tested: { label: 'Not tested', tone: 'pending', Icon: CircleDashed },
  unavailable: { label: 'Unavailable', tone: 'pending', Icon: CircleDashed },
  skipped: { label: 'Skipped', tone: 'pending', Icon: CircleDashed },
  draft: { label: 'Draft', tone: 'warn', Icon: Flag },
  cancelled: { label: 'Cancelled', tone: 'pending', Icon: Ban },
  superseded: { label: 'Superseded', tone: 'pending', Icon: Ban },
  rejected: { label: 'Rejected', tone: 'fail', Icon: CircleX },
  budget_exhausted: { label: 'Budget exhausted', tone: 'warn', Icon: CircleAlert },
  awaiting_evidence: { label: 'Awaiting evidence', tone: 'info', Icon: Clock3 },
  complete: { label: 'Complete', tone: 'pass', Icon: CircleCheck },
}

export function StatusBadge({ value, labelOverride }: { value?: string | null; labelOverride?: string }) {
  const key = (value || 'pending').toLowerCase()
  const info = META[key] ?? { label: value || 'Pending', tone: 'pending' as const, Icon: CircleDashed }
  const Icon = info.Icon
  return (
    <span className={`it-badge it-badge-${info.tone}`}>
      <Icon size={14} className={info.tone === 'info' ? 'it-spin' : undefined} />
      <span>{labelOverride || info.label}</span>
    </span>
  )
}
