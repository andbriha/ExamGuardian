import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export interface ViolationAlertDto {
  id: number;
  examSessionId: number;
  violationType: string;
  source?: 'client' | 'ai';
  priority?: 'Observation' | 'Warning' | 'Intervention';
  confidence: number;
  relativeTimestampSeconds: number;
  evidenceUrl?: string;
  metadata?: string;
  timestamp: string;
  eventId: string;
  blocksAcceptance?: boolean;
  isReviewed: boolean;
  reviewDecision: "Pending" | "Confirmed" | "Dismissed" | "NoViolation" | "InsufficientEvidence" | "LegacyReviewed";
  reviewVersion?: string;
  reviewNotes?: string;
  reviewHistoryJson?: string;
  reviewedAt?: string;
}

export type MotionTimes = Partial<Record<'face' | 'headMoved' | 'headLowered' |
  'shouldersMoved' | 'desk' | 'page' | 'handNearPage' | 'handMoved', number[]>>;

export interface VideoChunkDto {
  cameraReview?: {
    status: 'pending' | 'clear' | 'review' | 'unavailable';
    samples?: number;
    motion?: MotionTimes;
    paper?: {
      visibleSamples: number;
      comparisons: number;
      changes: {before: number; after: number}[];
    };
    intervals: {start: number; end: number; earlierStart?: number;
      reason: 'no_face' | 'multiple_faces' | 'cell_phone' | 'edge_candidate' | 'unclear' | 'desk_obscured' | 'repeated_motion'}[];
  };
  chunkIndex: number;
  fileName: string;
  sizeBytes: number;
  url: string;
  metadata?: { startOffsetSeconds?: number; durationSeconds?: number; stream: string; sha256?: string };
}

@Injectable({
  providedIn: 'root'
})
export class ViolationService {
  private apiUrl = `${environment.apiUrl}/Violations`;

  constructor(private http: HttpClient) {}

  getUnreviewed(examId?: number): Observable<ViolationAlertDto[]> {
    const query = examId && examId > 0 ? `?examId=${examId}` : '';
    return this.http.get<ViolationAlertDto[]>(`${this.apiUrl}/unreviewed${query}`);
  }

  getById(id: number): Observable<ViolationAlertDto> {
    return this.http.get<ViolationAlertDto>(`${this.apiUrl}/${id}`);
  }

  getBySession(sessionId: number): Observable<ViolationAlertDto[]> {
    return this.http.get<ViolationAlertDto[]>(`${this.apiUrl}/by-session/${sessionId}`);
  }

  markAsReviewed(id: number, decision: "Confirmed" | "Dismissed" | "NoViolation" | "InsufficientEvidence", notes: string, expectedVersion?: string): Observable<void> {
    return this.http.patch<void>(`${this.apiUrl}/${id}/review`, { decision, notes, expectedVersion });
  }

  getVideoChunks(sessionId: string | number, stream: "camera" | "screen" | "desk" = "camera"): Observable<VideoChunkDto[]> {
    return this.http.get<VideoChunkDto[]>(`${environment.apiUrl}/video/${sessionId}/chunks?stream=${stream}`);
  }
  getEvidence(eventId: string): Observable<Blob> { return this.http.get(`${this.apiUrl}/evidence/${eventId}`, {responseType: 'blob'}); }
}
