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
  violationCount: number;
  analysisStatus: string;
  evidenceStatus: string;
  audioStatus: string;
  score?: number;
  isFinished?: boolean;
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
  delivery: (s: StudentSessionView) => ['Partial', 'Unknown'].includes(s.evidenceStatus)
    || (!!s.isFinished && s.evidenceStatus === 'Pending'),
  review: (s: StudentSessionView) => s.pending > 0 || !!s.lateAnswerCount,
};
export type SessionFilter = keyof typeof sessionFilters;

function connectionStatus(session: LiveAttempt, now: number): StudentSessionView['status'] {
  const lastSeen = Date.parse(session.lastSeenAt ?? '');
  if (!Number.isFinite(lastSeen) || now - lastSeen > freshnessMs) return 'offline';
  const observations = session.pendingObservationCount + session.confirmedObservationCount;
  return observations > 0 ? 'warn' : 'ok';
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
    violationCount: s.violationCount,
    analysisStatus: s.isFinished && s.lastAnalysisAt
      ? "Frames received. Check the recordings."
      : s.lastAnalysisAt && now - Date.parse(s.lastAnalysisAt) < freshnessMs
        ? "Camera analysis active"
        : "Camera analysis unconfirmed",
    evidenceStatus: s.evidenceStatus,
    audioStatus: s.isFinished && s.lastAudioAt
      ? "Audio received. Check the recordings."
      : s.lastAudioAt && now - Date.parse(s.lastAudioAt) < freshnessMs
        ? "Audio analysis active"
        : "Audio analysis unconfirmed",
    isFinished: s.isFinished,
    score: s.score ?? undefined
  }));
}
