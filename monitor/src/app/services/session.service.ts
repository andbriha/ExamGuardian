import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export interface ExamSessionDto {
  recordScreen?: boolean;
  estimateGaze?: boolean;
  recordQuestionActivity?: boolean;
  requireDeskCamera?: boolean;
  id: number;
  reviewVersion?: string;
  identityVerificationSkipped?: boolean;
  studentId: string;
  correctiveGlassesAllowed?: boolean | null;
  studentName: string;
  examId: number;
  examTitle: string;
  startTime: string;
  endTime?: string;
  score?: number;
  scoreCalculated?: boolean;
  passingScoreAtStart: number;
  isFinished: boolean;
  violationCount: number;
  pendingObservationCount?: number;
  blockingPendingObservationCount?: number;
  confirmedObservationCount?: number;
  deadlineUtc?: string;
  lastSeenAt?: string;
  lastAnalysisAt?: string;
  lastAudioAt?: string;
  lastIdentityVerifiedAt?: string | null;
  identityChecksCount?: number;
  status: string;
  evidenceStatus: string;
  acceptedWithGap?: boolean;
  consentAcceptedAtUtc?: string | null;
  consentPolicyVersion?: string | null;
  integrityVerdict: string;
  integrityNotes?: string;
  integrityReviewedAt?: string;
  integrityReviewedBy?: string;
  integrityHistoryJson?: string;
}

export type LiveAttempt = Pick<ExamSessionDto,
  'id' | 'examId' | 'studentId' | 'studentName' | 'correctiveGlassesAllowed' | 'isFinished' | 'evidenceStatus' | 'violationCount'
> & {
  status?: string;
  lateAnswerCount?: number;
  deadlineUtc?: string;
  startTime?: string;
  endTime?: string;
  lastSeenAt: string | null;
  lastAnalysisAt: string | null;
  lastAudioAt: string | null;
  lastIdentityVerifiedAt?: string | null;
  identityChecksCount?: number;
  measuredOutageSeconds?: number;
  lastOutageSeconds?: number;
  concurrentOutageCount?: number;
  score: number | null;
  pendingObservationCount: number;
  blockingPendingObservationCount?: number;
  confirmedObservationCount: number;
};

@Injectable({
  providedIn: 'root'
})
export class SessionService {
  private apiUrl = `${environment.apiUrl}/ExamSessions`;

  constructor(private http: HttpClient) {}

  getAll(): Observable<ExamSessionDto[]> {
    return this.http.get<ExamSessionDto[]>(this.apiUrl);
  }

  getById(id: number): Observable<ExamSessionDto> {
    return this.http.get<ExamSessionDto>(`${this.apiUrl}/${id}`);
  }

  getByStudent(studentId: string): Observable<ExamSessionDto[]> {
    return this.http.get<ExamSessionDto[]>(`${this.apiUrl}/by-student/${studentId}`);
  }

  getByExam(examId: number): Observable<ExamSessionDto[]> {
    return this.http.get<ExamSessionDto[]>(`${this.apiUrl}/by-exam/${examId}`);
  }
  getLiveAttempts(examId: number): Observable<LiveAttempt[]> {
    return this.http.get<LiveAttempt[]>(`${environment.apiUrl}/Exams/${examId}/live-attempts`);
  }
  appeal(id: number) {
    return this.http.get<{reason: string; at: string; photo?: string}>(`${this.apiUrl}/${id}/interruption`);
  }
  decideAppeal(id: number, allow: boolean, notes: string, at: string) {
    return this.http.post(`${this.apiUrl}/${id}/interruption/decision`, {allow, notes, at});
  }
  decideExtraTime(id: number, minutes: number, reason: string) {
    return this.http.post<void>(`${this.apiUrl}/${id}/interruption/extra-time`, {minutes, reason});
  }

  terminate(id: number): Observable<ExamSessionDto> { return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/terminate`, {}); }
  written(id: number) {
    return this.http.get<{id: number; prompt: string; answer: string; maximum: number}[]>(`${this.apiUrl}/${id}/written`);
  }
  gradeWritten(id: number, awards: Record<number, number>, expectedVersion: string) {
    return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/written`, {awards, expectedVersion});
  }
  review(id: number, verdict: string, notes: string, expectedVersion?: string, recordingChecked = false, acceptIncompleteEvidence = false): Observable<ExamSessionDto> { return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/review`,{verdict,notes,...(recordingChecked ? {recordingChecked} : {}),...(acceptIncompleteEvidence ? {acceptIncompleteEvidence} : {}),...(expectedVersion ? {expectedVersion} : {})}); }
}
