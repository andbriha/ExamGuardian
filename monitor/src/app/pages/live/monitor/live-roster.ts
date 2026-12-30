import { resultVerdict } from '../../archive/group-results/group-results.model';
import { attemptLength } from '../../../services/evidence-timeline';
import { LiveAttempt } from '../../../services/session.service';

export interface StudentSessionView {
  sessionId: number;
  duration: number;
  lateAnswerCount?: number;
  correctiveGlassesAllowed?: boolean | null;
  studentId: string;
  name: string;
  progress: string;
  status: 'ok' | 'warn' | 'offline';
  pending: number;
  recordingChecks?: LiveAttempt['recordingChecks'];
  violationCount: number;
  analysisStatus: string;
  evidenceStatus: string;
  audioStatus: string;
  identityStatus: string;
  score?: number;
  isFinished?: boolean;
  verdict?: string;
  needsVerdict?: boolean;
  needsMarks?: boolean;
  awaitingReconnect?: boolean;
  resumeRequested?: boolean;
  extensionUntil?: number;
  measuredOutageSeconds?: number;
  lastOutageSeconds?: number;
  concurrentOutageCount?: number;
}

const freshnessMs = 30_000;

export const sessionFilters = {
  all: (s: StudentSessionView) => true,
  resume: (s: StudentSessionView) => !!s.resumeRequested || !!s.extensionUntil,
  connection: (s: StudentSessionView) => !s.isFinished && (s.status === 'offline' || !!s.awaitingReconnect),
  decision: (s: StudentSessionView) => !!s.isFinished && (!!s.needsVerdict || !!s.needsMarks),
  delivery: (s: StudentSessionView) => ['Partial', 'Unknown'].includes(s.evidenceStatus)
    || (!!s.isFinished && s.evidenceStatus === 'Pending'),
  review: (s: StudentSessionView) => s.pending > 0 || !!s.lateAnswerCount ||
    !!s.recordingChecks?.required || !!s.recordingChecks?.pending,
};
export type SessionFilter = keyof typeof sessionFilters;

// Sort once per roster refresh. A new request never replaces the open attempt.
function priority(s: StudentSessionView) {
  if (sessionFilters.resume(s)) return 0;
  if (sessionFilters.connection(s)) return 1;
  if (sessionFilters.review(s)) return 2;
  if (!s.isFinished) return 3;
  return sessionFilters.decision(s) ? 4 : 5;
}

export function compareSessions(a: StudentSessionView, b: StudentSessionView) {
  return priority(a) - priority(b)
    || (a.extensionUntil ?? Infinity) - (b.extensionUntil ?? Infinity)
    || a.sessionId - b.sessionId;
}

export function nextStep(s: StudentSessionView): string {
  if (sessionFilters.resume(s) || sessionFilters.connection(s)) return s.progress;
  if (s.lateAnswerCount) return 'Review late answers';
  if (s.pending) return s.pending === 1 ? '1 open observation' : s.pending + ' open observations';
  if (s.recordingChecks?.required) return 'Check recordings';
  if (s.recordingChecks?.pending) return 'Analyzing recordings';
  if (s.needsMarks) return 'Grade written work';
  if (s.verdict) return s.verdict;
  if (s.isFinished && s.progress === 'Finished') return 'Awaiting decision';
  return s.progress;
}

function connectionStatus(session: LiveAttempt, now: number): StudentSessionView['status'] {
  const lastSeen = Date.parse(session.lastSeenAt ?? '');
  if (!Number.isFinite(lastSeen) || now - lastSeen > freshnessMs) return 'offline';
  const observations = session.pendingObservationCount + session.confirmedObservationCount;
  return observations > 0 ? 'warn' : 'ok';
}

function identityVerificationStatus(session: LiveAttempt, now: number): string {
  const checks = session.identityChecksCount ?? 0;
  const checkWord = checks === 1 ? '1 check' : `${checks} checks`;
  const lastVerified = Date.parse(session.lastIdentityVerifiedAt ?? '');
  if (Number.isFinite(lastVerified)) {
    if (session.isFinished) {
      return checks > 0 ? `Identity re-checked (${checkWord})` : 'Identity re-checked';
    }
    const ageSeconds = Math.max(0, Math.round((now - lastVerified) / 1000));
    const ageText = ageSeconds < 60 ? `${ageSeconds}s ago` : `${Math.floor(ageSeconds / 60)}m ago`;
    return checks > 0 ? `Identity verified ${ageText} (${checkWord})` : `Identity verified ${ageText}`;
  }
  if (checks > 0) {
    return `Identity check ran (${checkWord}), no frontal match confirmed yet`;
  }
  return 'No periodic frontal identity re-check yet';
}

export function liveRoster(sessions: LiveAttempt[], examId: number, now = Date.now()): StudentSessionView[] {
  const relevant = examId > 0 ? sessions.filter(s => s.examId === examId) : sessions;
  return relevant.map(s => ({
    sessionId: s.id,
    lateAnswerCount: s.lateAnswerCount,
    duration: attemptLength(s.startTime, s.endTime),
    correctiveGlassesAllowed: s.correctiveGlassesAllowed,
    studentId: s.studentId,
    extensionUntil: s.status === 'ExtraTimeRequested' && s.deadlineUtc
      ? Date.parse(s.deadlineUtc) + 300_000 : undefined,
    measuredOutageSeconds: s.measuredOutageSeconds,
    lastOutageSeconds: s.lastOutageSeconds,
    concurrentOutageCount: s.concurrentOutageCount,
    resumeRequested: s.status === 'ResumeRequested',
    name: s.studentName || `Student #${s.studentId.substring(0, 8)}`,
    progress: s.isFinished ? (s.status === 'AccessClosed' ? 'Access closed' : 'Finished')
      : s.status === 'ExtraTimeRequested' ? 'Extra time requested'
      : s.status === 'AwaitingReconnect' ? 'Waiting for reconnection'
      : s.status === 'Extended' ? 'Extra time granted'
      : s.status === 'ResumeRequested' ? 'Permission requested'
      : s.status === 'ResumeApproved' ? 'Cleared to resume'
      : connectionStatus(s, now) === 'offline' ? 'No recent contact' : 'In progress',
    status: connectionStatus(s, now),
    pending: s.pendingObservationCount,
    recordingChecks: s.recordingChecks,
    violationCount: s.violationCount,
    analysisStatus: s.isFinished && s.lastAnalysisAt
      ? "Frames received. Check the recordings"
      : s.lastAnalysisAt && now - Date.parse(s.lastAnalysisAt) < freshnessMs
        ? "Camera analysis active"
        : "Camera analysis unconfirmed",
    evidenceStatus: s.evidenceStatus,
    audioStatus: s.isFinished && s.lastAudioAt
      ? "Audio received. Check the recordings"
      : s.lastAudioAt && now - Date.parse(s.lastAudioAt) < freshnessMs
        ? "Audio analysis active"
        : "Audio analysis unconfirmed",
    identityStatus: identityVerificationStatus(s, now),
    isFinished: s.isFinished,
    verdict: s.isFinished && (s.identityVerificationSkipped || (s.integrityVerdict && s.integrityVerdict !== 'UnderReview'))
      ? resultVerdict({...s, integrityVerdict: s.integrityVerdict ?? 'UnderReview'}) : undefined,
    needsVerdict: s.isFinished && !['Accepted', 'Rejected', 'Retake'].includes(s.integrityVerdict ?? ''),
    needsMarks: ['PendingGrading', 'TimedOutPendingGrading'].includes(s.status ?? ''),
    awaitingReconnect: s.status === 'AwaitingReconnect',
    score: s.score ?? undefined
  }));
}
