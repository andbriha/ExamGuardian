import { Decision, nextObservation, ObservationReview } from '../../../review/observation-review';
import { RecordingContext } from '../../../services/recording-context';
import { attemptLength } from '../../../services/evidence-timeline';
import { confidenceLabel, getViolationLabel, getViolationDetail, isClientReported, observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer, EvidenceStream } from '../../../services/evidence-player';
import { Component, OnInit, ViewChild, ChangeDetectorRef, OnDestroy } from '@angular/core';
import { ObservationForm } from '../../../review/observation-form';
import { CommonModule, Location } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { SessionService, ExamSessionDto } from '../../../services/session.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { ExamService } from '../../../services/exam.service';

@Component({
  selector: 'app-violation-detail',
  standalone: true,
  imports: [CommonModule, RouterModule, ObservationForm, RecordingContext],
  templateUrl: './violation-detail.html',
  styleUrls: ['./violation-detail.css']
})
export class ViolationDetailComponent implements OnInit, OnDestroy {
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild(RecordingContext) context?: RecordingContext;
  readonly Math = Math;

  private readonly destroyed=new Subject<void>();
  evidenceImageUrl = "";
  evidenceError = "";
  violationId: string = '';
  currentViolation: ViolationAlertDto | null = null;
  get speechTranscript(): string {
    try {
      const metadata = JSON.parse(this.currentViolation?.metadata || '{}');
      return typeof metadata?.transcript === 'string' ? metadata.transcript : '';
    } catch { return ''; }
  }
  sessionViolations: ViolationAlertDto[] = [];
  readonly player: EvidencePlayer;
  activeMarker: ViolationAlertDto | null = null;

  studentInfo = {
    name: 'Loading...',
    initials: 'SI',
    login: 'student',
    examName: 'Exam',
    group: 'No group specified'
  };

  constructor(
    private route: ActivatedRoute,
    private location: Location,
    private violationService: ViolationService,
    private sessionService: SessionService,
    private examService: ExamService,
    private cdr: ChangeDetectorRef
  ) {
    this.review = new ObservationReview(violationService, this.destroyed, () => this.cdr.detectChanges());
    this.player = new EvidencePlayer(
      violationService,
      () => this.context?.face?.nativeElement,
      () => { this.context?.sync(); this.cdr.detectChanges(); },
    );
  }

  ngOnInit(): void {
    this.violationId = this.route.snapshot.paramMap.get('id') || '';
    this.loadData();
  }

  ngOnDestroy(): void {
    this.player.clear();
    this.destroyed.next();
    this.destroyed.complete();
    if (this.evidenceImageUrl) URL.revokeObjectURL(this.evidenceImageUrl);
  }

  loadData(): void {
    const numId = parseInt(this.violationId, 10);
    if (isNaN(numId)) return;

    this.violationService.getById(numId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (vio) => {
        this.selectObservation(vio);
        this.loadSessionData(vio.examSessionId, vio);
      },
      error: (err) => {
        this.review.error = 'Could not load observations. Refresh the page.'; this.cdr.detectChanges();
      }
    });
  }

  private loadSessionData(sessionId: number, targetViolation: ViolationAlertDto): void {
    // 1. Load all violations for this session to populate timeline markers
    this.violationService.getBySession(sessionId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (violations) => {
        this.sessionViolations = (violations || []).map(row => row.id === targetViolation.id ? targetViolation : row);
        this.cdr.detectChanges();
      },
      error: () => {
        this.sessionViolations = [targetViolation];
      }
    });

    // 2. Load session info to get student name and exam title
    this.sessionService.getById(sessionId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (session: ExamSessionDto) => {
        this.camera = session.proctoring?.faceCamera !== 'Off';
        this.recordScreen = (session.proctoring?.recordScreen ?? session.recordScreen) !== false;
        this.analyzeDesk = session.proctoring?.deskCamera !== 'RecordOnly';
        this.logging = !!session.recordQuestionActivity;
        this.expired = session.evidenceStatus === 'Expired';
        this.live = !session.isFinished;
        this.duration = attemptLength(session.startTime, session.endTime);
        this.estimateGaze = !!session.estimateGaze;
        this.correctiveGlassesAllowed = session.correctiveGlassesAllowed;
        this.requireDeskCamera = !!session.requireDeskCamera;
        this.sessionExamId = session.examId;
        if (!this.expired && (this.camera || this.recordScreen)) {
          this.player.load(sessionId, this.camera ? 'camera' : 'screen', targetViolation.relativeTimestampSeconds);
        } else {
          this.player.clear();
        }
        const studentName = session.studentName || `Student #${session.studentId.substring(0, 8)}`;
        const initials = studentName.split(' ').map(w => w[0]).join('').substring(0, 2).toUpperCase() || 'ST';
        this.studentInfo = {
          name: studentName,
          initials,
          login: session.studentId,
          examName: session.examTitle || `Exam #${session.examId}`,
          group: 'No group specified'
        };
        this.cdr.detectChanges();
      },
      error: () => {
        this.studentInfo = {
          name: `Session #${sessionId}`,
          initials: 'SE',
          login: `session_${sessionId}`,
          examName: `Session exam #${sessionId}`,
          group: 'No group specified'
        };
      }
    });
  }

  changeStream(stream: EvidenceStream): void {
    if (this.currentViolation) {
      this.player.load(this.currentViolation.examSessionId, stream, this.player.captureTime);
    }
  }

  logging = false;
  expired = false;
  live = false;
  duration = 0;

  private evidenceRequest?: Subscription;
  camera = false;
  recordScreen = false;
  analyzeDesk = true;
  estimateGaze = false;
  correctiveGlassesAllowed?: boolean | null;
  requireDeskCamera = false;
  sessionExamId: number | null = null;
  readonly review: ObservationReview;
  selectObservation(v: ViolationAlertDto): void {
    if (this.review.busy) return;
    if (this.currentViolation?.id === v.id) return;
    this.review.select(this.currentViolation, v);
    this.location.replaceState('/violation/' + v.id);
    this.currentViolation = v; this.violationId = String(v.id); this.activeMarker = v;
    this.loadFrame(v);
  }

  private loadFrame(v: ViolationAlertDto): void {
    this.evidenceRequest?.unsubscribe();
    this.evidenceError = '';
    if (this.evidenceImageUrl) URL.revokeObjectURL(this.evidenceImageUrl);
    this.evidenceImageUrl = '';
    if (!v.eventId || v.source === 'client') return;
    this.evidenceRequest = this.violationService.getEvidence(v.eventId)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: blob => {
          this.evidenceImageUrl = URL.createObjectURL(blob);
          this.cdr.detectChanges();
        },
        error: () => {
          this.evidenceError = 'Observation frame unavailable. Check the recording.';
          this.cdr.detectChanges();
        },
      });
  }

  get reviewHistory(): { decision: string; notes: string; at: string; reviewerId: string }[] {
    try { const entries = JSON.parse(this.currentViolation?.reviewHistoryJson || '[]'); return Array.isArray(entries) ? entries.slice().reverse() : []; } catch { return []; }
  }
  reloadObservation(): void {
    const target = this.currentViolation;
    if (!target) return;
    this.review.reload(target, () => {
      this.updateTimeline(target);
      this.loadFrame(target);
    });
  }

  private updateTimeline(target: ViolationAlertDto): void {
    this.sessionViolations = this.sessionViolations.map(row => row.id === target.id ? target : row);
  }

  saveSelected(next = false): void { if (this.review.decision) this.saveReview(this.review.decision, next); }
  seekToViolation(v: ViolationAlertDto): void {
    if (this.review.busy) return;
    this.selectObservation(v);
    this.evidenceError = '';
    this.activeMarker = v;
    if (this.context) { this.context.jump({time: v.relativeTimestampSeconds}); return; }
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'The segment for this moment is missing or its time is unknown.';
      return;
    }
  }


  readonly confidenceLabel = confidenceLabel;
  readonly isClientReported = isClientReported;
  readonly getViolationLabel = getViolationLabel;
  readonly getViolationDetail = getViolationDetail;
  formatTime(sec: number): string {
    const total = Math.floor(sec || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  goBack(): void {
    this.location.back();
  }

  confirmViolation(): void { this.saveReview('Confirmed'); }
  rejectViolation(): void { this.saveReview('Dismissed'); }
  noViolation(): void { this.saveReview('NoViolation'); }
  insufficientEvidence(): void { this.saveReview('InsufficientEvidence'); }
  private saveReview(decision: Decision, advance = false): void {
    const target = this.currentViolation;
    if (!target) return;
    this.review.save(target, decision, () => {
      this.updateTimeline(target);
      if (!advance) return;
      const next = nextObservation(this.sessionViolations, target);
      if (next) this.seekToViolation(next);
      else this.review.success += ' No new observations in this attempt.';
    });
  }
}
