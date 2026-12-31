import type { ExamSessionDto } from '../../../services/session.service';
import type { GroupResultRow } from '../group-results/group-results.model';

export const lanes = {
  pending: 'Pending work',
  evidence: 'Evidence checks',
  written: 'Written responses',
  finished: 'All finished'
};
export type Lane = keyof typeof lanes;
export interface ReviewItem {
  id: number;
  name: string;
  login: string;
  written: boolean;
  evidence: boolean;
  pending: boolean;
  task: string;
}

export function needsMarks(s: ExamSessionDto): boolean {
  return s.integrityVerdict !== 'Retake' && ['PendingGrading', 'TimedOutPendingGrading'].includes(s.status);
}

export function reviewItem(row: GroupResultRow): ReviewItem | undefined {
  const s = row.latest;
  if (!s?.isFinished) return;
  const written = needsMarks(s);
  const pending = written || !['Accepted', 'Rejected', 'Retake'].includes(s.integrityVerdict);
  const checks = s.recordingChecks;
  const blocking = s.blockingPendingObservationCount ?? s.pendingObservationCount;
  const task = s.lateAnswerCount ? 'Review late answers'
    : blocking ? 'Decisions required · ' + blocking
    : s.confirmedObservationCount ? 'Confirmed events · ' + s.confirmedObservationCount
    : checks?.required ? 'Recording checks · ' + checks.required
    : checks?.pending ? 'Analyzing clips'
    : !['Delivered', 'NotRequired', 'Expired'].includes(s.evidenceStatus) ? 'Check delivery'
    : s.integrityVerdict === 'Inconclusive' ? 'Insufficient evidence' : '';
  return {
    id: s.id, name: row.student.fullName, login: row.student.login,
    written, pending, evidence: pending && !!task,
    task: pending ? task || (written ? 'Grade responses' : 'Review attempt') : 'View decision'
  };
}

// Freeze membership before grading. A saved verdict must not move the next student
// to an earlier page or silently replace the attempt currently being read.
export class ReviewQueue {
  index = 0;
  readonly saved = new Set<number>();
  constructor(readonly lane: Lane, readonly items: ReviewItem[]) {}
  get current() { return this.items[this.index]; }
  get reachedEnd() { return this.index + 1 >= this.items.length; }
  move(index: number) {
    if (!this.items[index]) return;
    this.index = index;
  }
}

export function buildQueue(items: ReviewItem[], lane: Lane) {
  const unique = new Map<number, ReviewItem>();
  for (const item of items) {
    if (lane === 'finished' || item[lane]) unique.set(item.id, item);
  }
  return new ReviewQueue(lane, [...unique.values()]);
}
