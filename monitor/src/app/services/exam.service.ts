import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export interface QuestionOptionDto {
  id?: number;
  text: string;
  orderIndex: number;
}

export interface QuestionDto {
  id?: number;
  text: string;
  points: number;
  multipleAnswers?: boolean;
  hasAudio?: boolean;
  correctIndex?: number;
  orderIndex?: number;
  options: QuestionOptionDto[];
}

export interface ExamDto {
  id: number;
  title: string;
  description?: string;
  passingScore?: number;
  maxAttempts?: number;
  allowedGroup?: string;
  allowedObjects?: string[];
  lobbyMinutes?: number;
  entryWindowMinutes?: number;
  recordScreen?: boolean;
  estimateGaze?: boolean;
  disconnectPolicy?: 'Strict' | 'Balanced' | 'Lenient';
  recordQuestionActivity?: boolean;
  requireDeskCamera?: boolean;
  allowDigitalScratchpad?: boolean;
  allowSpeech?: boolean;
  flagHeadMovement?: boolean;
  shuffleQuestions?: boolean;
  shuffleOptions?: boolean;
  durationMinutes: number;
  scheduledStartTime?: string;
  scheduledStartLocal?: string;
  timeZoneId?: string;
  scheduledEndTime?: string;
  serverTimeUtc?: string;
  entryClosesUtc?: string;
  activeDeadlineUtc?: string;
  createdAt?: string;
  creatorId?: string;
  questionCount?: number;
  questions?: QuestionDto[];
}

export interface ActiveExamSummary {
  id: number;
  title: string;
  allowedGroup: string | null;
  durationMinutes: number;
  entryWindowMinutes?: number;
  entryClosesUtc?: string;
  lobbyOpen?: boolean;
  lobbyStudents?: string[];
  scheduledStartTime?: string;
  activeAttempts: number;
  totalAttempts: number;
}

export interface CreateExamDto {
  glassesStudentIds?: string[];
  title: string;
  description?: string;
  scheduledStartTime?: string;
  scheduledStartLocal?: string;
  timeZoneId?: string;
  scheduledEndTime?: string;
  serverTimeUtc?: string;
  passingScore?: number;
  maxAttempts?: number;
  allowedGroup?: string;
  allowedObjects?: string[];
  lobbyMinutes?: number;
  entryWindowMinutes?: number;
  recordScreen?: boolean;
  estimateGaze?: boolean;
  disconnectPolicy?: 'Strict' | 'Balanced' | 'Lenient';
  recordQuestionActivity?: boolean;
  requireDeskCamera?: boolean;
  allowDigitalScratchpad?: boolean;
  allowSpeech?: boolean;
  flagHeadMovement?: boolean;
  shuffleQuestions?: boolean;
  shuffleOptions?: boolean;
  durationMinutes: number;
  creatorId?: string;
  questions: {
    text: string;
    points: number;
    correctIndex: number;
    interaction?: {kind: string; rows: {prompt: string; accepted: string[]}[]};
    written?: boolean;
    correctIndices?: number[];
    audioWav?: string;
    orderIndex: number;
    options: string[];
  }[];
}

export interface EnvironmentOverrideDto {
  id: number;
  examId: number;
  studentId: string;
  studentName: string;
  studentLogin: string;
  grantedBy: string;
  grantedAt: string;
  reason: string;
  scopes: ('vm' | 'displays' | 'camera' | 'programs')[];
}

export interface OverrideStudentDto {
  id: string;
  fullName: string;
  login: string;
  group?: string;
}

export interface EnvironmentOverridesResponse {
  overrides: EnvironmentOverrideDto[];
  students: OverrideStudentDto[];
}

export interface QtiPreview {
  questions: { text: string; points: number; correctIndex: number; options: string[] }[];
  issues: { file: string; message: string }[];
  canImport: boolean;
  notice: string;
}

@Injectable({
  providedIn: 'root'
})
export class ExamService {
  private apiUrl = `${environment.apiUrl}/Exams`;

  constructor(private http: HttpClient) {}

  getActiveSummary(): Observable<ActiveExamSummary[]> {
    return this.http.get<ActiveExamSummary[]>(`${this.apiUrl}/active-summary`);
  }

  getAll(): Observable<ExamDto[]> {
    return this.http.get<ExamDto[]>(this.apiUrl);
  }

  getById(id: number): Observable<ExamDto> {
    return this.http.get<ExamDto>(`${this.apiUrl}/${id}`);
  }

  create(dto: CreateExamDto): Observable<ExamDto> {
    return this.http.post<ExamDto>(this.apiUrl, dto);
  }

  importQti(file: File): Observable<QtiPreview> {
    const body = new FormData(); body.append('file', file);
    return this.http.post<QtiPreview>(`${this.apiUrl}/import-qti`, body);
  }

  delete(id: number): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/${id}`);
  }

  getEnvironmentOverrides(examId: number): Observable<EnvironmentOverridesResponse> {
    return this.http.get<EnvironmentOverridesResponse>(`${this.apiUrl}/${examId}/environment-overrides`);
  }

  grantEnvironmentOverride(examId: number, studentId: string, scopes: string[], reason: string): Observable<EnvironmentOverrideDto> {
    return this.http.post<EnvironmentOverrideDto>(`${this.apiUrl}/${examId}/environment-overrides`, { studentId, scopes, reason });
  }

  revokeEnvironmentOverride(examId: number, studentId: string): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/${examId}/environment-overrides/${studentId}`);
  }
}
