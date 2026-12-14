import { LiveAttempt } from '../../../services/session.service';

export interface StudentSessionView {
  sessionId: number;
  studentId: string;
  name: string;
  progress: string;
  status: 'ok' | 'warn' | 'offline';
  violationCount: number;
  analysisStatus: string;
  evidenceStatus: string;
  audioStatus: string;
  score?: number;
  isFinished?: boolean;
  resumeRequested?: boolean;
}

const freshnessMs = 30_000;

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
    studentId: s.studentId,
    resumeRequested: s.status === 'ResumeRequested',
    name: s.studentName || `Студент #${s.studentId.substring(0, 8)}`,
    progress: s.isFinished ? 'Завершено' : 'Складання',
    status: connectionStatus(s, now),
    violationCount: s.violationCount,
    analysisStatus: s.isFinished && s.lastAnalysisAt
      ? "Кадри надходили; перевірте записи"
      : s.lastAnalysisAt && now - Date.parse(s.lastAnalysisAt) < freshnessMs
        ? "Камера аналізується"
        : "Аналіз камери не підтверджено",
    evidenceStatus: s.evidenceStatus,
    audioStatus: s.isFinished && s.lastAudioAt
      ? "Аудіо надходило; перевірте записи"
      : s.lastAudioAt && now - Date.parse(s.lastAudioAt) < freshnessMs
        ? "Аудіо аналізується"
        : "Аудіоаналіз не підтверджено",
    isFinished: s.isFinished,
    score: s.score ?? undefined
  }));
}
