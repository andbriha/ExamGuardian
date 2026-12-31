import { ProctoringPolicy } from './proctoring';
import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { environment } from '../../environments/environment';

export interface RecordingChecklist {
  pending: number;
  interruption: boolean;
  clips: { stream: 'camera' | 'desk'; index: number; reason: string; startSeconds: number | null }[];
  version: string;
}

export interface ExamSessionDto {
  proctoring?: ProctoringPolicy;
  recordingReview?: RecordingChecklist;
  recordingChecks?: { pending: number; required: number } | null;
  recordScreen?: boolean;
  estimateGaze?: boolean;
  recordQuestionActivity?: boolean;
  requireDeskCamera?: boolean;
  id: number;
  reviewVersion?: string;
  identityVerificationSkipped?: boolean;
  checkInMethod?: 'AccountOnly' | 'ManualExaminerReview' | 'Automatic' | 'Development' | null;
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
  lateAnswerCount?: number;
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

export interface PendingAdmissionRequest {
  id: number;
  examId: number;
  studentId: string;
  studentName: string;
  studentLogin: string;
  studentGroup: string;
  hasReferencePhoto: boolean;
  openingReview?: boolean;
  promptText: string;
  verificationCode: string;
  failureReason?: string | null;
  studentNote?: string | null;
  submittedAtUtc: string;
  expiresAtUtc: string;
}

export type LiveAttempt = Pick<ExamSessionDto,
  'proctoring' | 'checkInMethod' | 'id' | 'examId' | 'studentId' | 'studentName' | 'correctiveGlassesAllowed' | 'isFinished' | 'evidenceStatus' | 'violationCount' | 'recordingChecks' | 'identityVerificationSkipped' | 'acceptedWithGap'
> & {
  status?: string;
  integrityVerdict?: string;
  lateAnswerCount?: number;
  deadlineUtc?: string;
  savedCount?: number | null;
  answerRevision?: number | null;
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
  pendingAdmissionRequests(examId: number): Observable<PendingAdmissionRequest[]> {
    return this.http.get<PendingAdmissionRequest[]>(`${environment.apiUrl}/Exams/${examId}/admission-requests/pending`);
  }
  admissionRequestPhoto(requestId: number, kind: 'photo' | 'face' = 'photo'): Observable<Blob> {
    return this.http.get(`${environment.apiUrl}/admission-requests/${requestId}/${kind}`, { responseType: 'blob' });
  }
  admissionRequestPhotoWithSource(requestId: number, kind: 'photo' | 'face' = 'photo'): Observable<{ blob: Blob; source: string | null }> {
    return this.http.get(`${environment.apiUrl}/admission-requests/${requestId}/${kind}`, {
      responseType: 'blob',
      observe: 'response',
    }).pipe(map(res => ({ blob: res.body as Blob, source: res.headers.get('X-Reference-Source') })));
  }
  studentReferencePhoto(studentId: string): Observable<Blob> {
    return this.http.get(`${environment.apiUrl}/Students/${studentId}/photo`, { responseType: 'blob' });
  }
  decideAdmissionRequest(requestId: number, approve: boolean, notes: string, verificationBasis: string) {
    return this.http.post(`${environment.apiUrl}/admission-requests/${requestId}/decision`, { approve, notes, verificationBasis });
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
  review(id: number, verdict: string, notes: string, expectedVersion?: string, recordingChecked = false,
         acceptIncompleteEvidence = false, recordingVersion?: string): Observable<ExamSessionDto> {
    return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/review`, {
      verdict, notes,
      ...(expectedVersion ? {expectedVersion} : {}),
      ...(recordingVersion ? {recordingVersion} : {}),
      ...(recordingChecked ? {recordingChecked} : {}),
      ...(acceptIncompleteEvidence ? {acceptIncompleteEvidence} : {}),
    });
  }
}
