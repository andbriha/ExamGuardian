import { Decision, nextObservation, ObservationReview } from './observation-review';
import { EvidenceMarkersPipe } from '../../../services/evidence-markers.pipe';
import { observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer, EvidenceStream } from '../../../services/evidence-player';
import { Component, OnInit, ViewChild, ElementRef, ChangeDetectorRef, OnDestroy } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule, Location } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { SessionService, ExamSessionDto } from '../../../services/session.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { ExamService } from '../../../services/exam.service';

@Component({
  selector: 'app-violation-detail',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, EvidenceMarkersPipe],
  templateUrl: './violation-detail.html',
  styleUrls: ['./violation-detail.css']
})
export class ViolationDetailComponent implements OnInit, OnDestroy {
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild('videoPlayer') videoRef?: ElementRef<HTMLVideoElement>;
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
      () => this.videoRef?.nativeElement,
      () => this.cdr.detectChanges(),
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
        this.requireDeskCamera = !!session.requireDeskCamera;
        this.sessionExamId = session.examId;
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

    // 3. Load video chunks for this session
    this.player.load(sessionId, this.player.stream, targetViolation.relativeTimestampSeconds);
  }

  changeStream(stream: EvidenceStream): void {
    if (this.currentViolation) {
      this.player.load(this.currentViolation.examSessionId, stream, this.player.captureTime);
    }
  }

  selectChunk(index: number): void {
    this.player.selectChunk(index);
    this.activeMarker = null;
  }

  private evidenceRequest?: Subscription;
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
    if (!v.eventId) return;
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
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'The segment for this moment is missing or its time is unknown.';
      return;
    }
    this.activeMarker = v;
  }


  confidenceLabel(v: ViolationAlertDto): string { return ['cell_phone','book','laptop'].includes(v.violationType) ? `Object detector score: ${Math.round(v.confidence*100)}%` : 'Context review required'; }
  getViolationLabel(type: string): string {
    const map: Record<string, string> = {
      'identity_uncertain': 'Identity needs to be rechecked',
      'cell_phone': 'Object resembling a phone',
      'book': 'Object resembling a book',
      'laptop': 'Object resembling a laptop',
      'extra_person': 'Possible additional person in the frame',
      'analysis_unavailable': 'Prolonged insufficient frame quality',
      'micro_earpiece': 'Micro-earpiece in ear',
      'earphone_detected': 'Headphones detected',
      'looking_away_left': 'Head turned left',
      'looking_away_right': 'Head turned right',
      'looking_down': 'Head tilted down',
      'looking_away': 'Looking away',
      'multiple_faces': 'Multiple faces detected: check the context',
      'face_missing': 'Face not recognized in the frame',
      'voice_detected': 'Speech activity',
      'voice_activity': 'Speech activity',
      'background_noise': 'Background noise',
      'app_switched': 'Window switching',
      'prohibited_app': 'Prohibited program (Discord/Telegram etc)',
      'discord_detected': 'Discord in the background',
      'telegram_detected': 'Telegram in the background',
      'remote_control': 'Remote access (AnyDesk/TeamViewer)',
      'virtual_machine': 'Running in a virtual machine (VM)',
      'vm_detected': 'Virtual machine (VM)',
      'spoofed_process': 'Attempt to disguise a process (Spoofing)',
      'virtual_camera': 'Virtual camera (OBS/ManyCam)',
      'multiple_monitors': 'Multiple monitors connected'
    };
    return map[type] || `${type}`;
  }

  getViolationDetail(v: ViolationAlertDto | null): string {
    if (!v?.metadata) return '';
    try {
      const meta = JSON.parse(v.metadata);
      if (meta.desc) return meta.desc;
      if (meta.app) return `Program: ${meta.app}`;
      if (meta.details) return `Details: ${meta.details}`;
      if (meta.direction && meta.yaw !== undefined) return `Turn: ${meta.direction} (yaw: ${meta.yaw}, pitch: ${meta.pitch})`;
      if (meta.earpiece_type) return `Earpiece: ${meta.earpiece_type} (${meta.side || 'ear'})`;
      if (meta.speech_seconds) return `Speech duration: ${meta.speech_seconds} s`;
    } catch {}
    return '';
  }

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
