import { Injectable } from '@angular/core';
import { HttpClient, HttpResponse } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export interface ExamSessionDto {
  id: number;
  reviewVersion?: string;
  identityVerificationSkipped?: boolean;
  studentId: string;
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
  confirmedObservationCount?: number;
  deadlineUtc?: string;
  lastSeenAt?: string;
  lastAnalysisAt?: string;
  lastAudioAt?: string;
  status: string;
  evidenceStatus: string;
  integrityVerdict: string;
  integrityNotes?: string;
  integrityReviewedAt?: string;
  integrityReviewedBy?: string;
  integrityHistoryJson?: string;
}

export type LiveAttempt = Pick<ExamSessionDto,
  'id' | 'examId' | 'studentId' | 'studentName' | 'isFinished' | 'evidenceStatus' | 'violationCount'
> & {
  lastSeenAt: string | null;
  lastAnalysisAt: string | null;
  lastAudioAt: string | null;
  score: number | null;
  pendingObservationCount: number;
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
  getPreview(id: number): Observable<HttpResponse<Blob>> { return this.http.get(`${this.apiUrl}/${id}/preview`, { responseType: 'blob', observe: 'response' }); }
  terminate(id: number): Observable<ExamSessionDto> { return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/terminate`, {}); }
  review(id: number, verdict: string, notes: string, expectedVersion?: string): Observable<ExamSessionDto> { return this.http.post<ExamSessionDto>(`${this.apiUrl}/${id}/review`,{verdict,notes,...(expectedVersion ? {expectedVersion} : {})}); }
}
