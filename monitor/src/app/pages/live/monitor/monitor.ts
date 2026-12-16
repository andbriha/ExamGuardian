import { EvidenceMarkersPipe } from '../../../services/evidence-markers.pipe';
import { observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer, EvidenceStream } from '../../../services/evidence-player';
import { Component, OnInit, OnDestroy, ViewChild, ElementRef, ChangeDetectorRef } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ExamService, ExamDto } from '../../../services/exam.service';
import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { SessionService } from '../../../services/session.service';

import { AlertQueue, AlertView } from './alert-queue';
import { AttemptDecisions } from './attempt-decisions';
import { liveRoster, StudentSessionView } from './live-roster';

@Component({
  selector: 'app-monitor',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, EvidenceMarkersPipe],
  templateUrl: './monitor.html',
  styleUrl: './monitor.css'
})
export class MonitorComponent implements OnInit, OnDestroy {
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild('dispatcherVideo') videoRef?: ElementRef<HTMLVideoElement>;
  readonly Math = Math;

  examId: string | null = null;
  exam: ExamDto | null = null;
  
  students: StudentSessionView[] = [];
  sessionSearch = '';

  get matchingSessions() {
    const query = this.sessionSearch.trim().toLowerCase();
    if (!query) return this.students;
    return this.students.filter(s =>
      s.name.toLowerCase().includes(query) || String(s.sessionId) === query.replace(/^#/, '')
    );
  }
  selectedSession: StudentSessionView | null = null;
  readonly queue: AlertQueue;
  readonly decisions: AttemptDecisions;
  rosterError = '';

  // Video & Timeline states
  sessionViolations: ViolationAlertDto[] = [];
  readonly player: EvidencePlayer;
  activeViolationMarker: ViolationAlertDto | null = null;
  
  evidenceError = '';
  previewUrl = '';
  previewCapturedAt = '';
  private previewTimer: any = null;
  private previewRequest?: Subscription;
  private finalPreviewLoaded = false;
  private initialSessionId: number | null = null;
  private readonly destroyed = new Subject<void>();
  private observationsRequest?: Subscription;
  private rosterRequest?: Subscription;
  private pollInterval: any = null;

  constructor(
    private route: ActivatedRoute,
    private examService: ExamService,
    private violationService: ViolationService,
    private sessionService: SessionService,
    private cdr: ChangeDetectorRef
  ) {
    const changed = () => this.cdr.detectChanges();
    this.queue = new AlertQueue(violationService, type => this.getViolationLabel(type), this.destroyed, changed);
    this.decisions = new AttemptDecisions(sessionService, this.destroyed, changed, () => this.reloadAfterDecision());
    this.player = new EvidencePlayer(
      violationService,
      () => this.videoRef?.nativeElement,
      () => this.cdr.detectChanges(),
    );
  }

  ngOnInit() {
    this.examId = this.route.snapshot.paramMap.get('id');
    this.initialSessionId = Number(this.route.snapshot.queryParamMap.get("session")) || null;
    this.loadData();
    this.previewTimer = setInterval(() => this.refreshPreview(), 2000);
    this.pollInterval = setInterval(() => this.loadSessions(Number(this.examId)), 8000);
  }

  ngOnDestroy() {
    this.player.clear();
    this.destroyed.next(); this.destroyed.complete();
    if (this.previewTimer) clearInterval(this.previewTimer);
    this.clearPreview();
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
    }
  }

  loadData() {
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    if (!isNaN(numId)) {
      this.examService.getById(numId).pipe(takeUntil(this.destroyed)).subscribe({
        next: (ex) => {
          this.exam = ex;
          this.loadSessions(numId);
        },
        error: () => {
          this.loadSessions(numId);
        }
      });
    } else {
      this.loadSessions(0);
    }
  }

  private reloadAfterDecision(): void {
    // An earlier poll can still contain the pre-decision status.
    this.rosterRequest?.unsubscribe();
    this.loadSessions(Number(this.examId));
  }

  private loadSessions(examIdNum: number): void {
    if (this.rosterRequest && !this.rosterRequest.closed) return;
    this.rosterRequest = this.sessionService.getLiveAttempts(examIdNum).pipe(takeUntil(this.destroyed)).subscribe({
      next: (sessions) => {
        this.rosterError = '';
        this.students = liveRoster(sessions, examIdNum);
        this.queue.setRoster(this.students);
        this.syncSelection();
        this.queue.refresh();
        this.cdr.detectChanges();
      },
      error: () => {
        this.rosterError = "Session data temporarily unavailable.";
        this.cdr.detectChanges();
      }
    });
  }

  private syncSelection(): void {
    const current = this.students.find(s => s.sessionId === this.selectedSession?.sessionId);
    if (current) {
      if (this.selectedSession?.resumeRequested && !current.resumeRequested) {
        this.decisions.select(current.sessionId);
      }
      this.selectedSession = current;
      this.refreshSelectedEvidence();
      return;
    }

    const next = this.students.find(s => s.sessionId === this.initialSessionId) ?? this.students[0];
    if (next) {
      this.selectSession(next);
      return;
    }

    this.selectedSession = null;
    this.decisions.select();
    this.observationsRequest?.unsubscribe();
    this.player.clear();
    this.sessionViolations = [];
    this.activeViolationMarker = null;
    this.clearPreview();
  }

  selectSession(st: StudentSessionView, target?: ViolationAlertDto) {
    this.observationsRequest?.unsubscribe();
    this.clearPreview();
    this.evidenceError = '';
    this.selectedSession = st;
    this.decisions.select(st.sessionId);
    this.sessionViolations = [];
    this.activeViolationMarker = target ?? null;
    this.player.load(st.sessionId, this.player.stream, target?.relativeTimestampSeconds);

    this.loadObservations(st.sessionId);
  }

  private refreshSelectedEvidence(): void {
    const id = this.selectedSession?.sessionId;
    if (!id) return;
    this.player.refresh();
    this.loadObservations(id);
  }

  private loadObservations(sessionId: number): void {
    if (this.observationsRequest && !this.observationsRequest.closed) return;
    this.observationsRequest = this.violationService.getBySession(sessionId)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: events => {
          this.sessionViolations = events ?? [];
          this.cdr.detectChanges();
        },
        error: () => { /* Keep visible observations if polling fails. */ },
      });
  }

  selectChunk(index: number): void {
    this.player.selectChunk(index);
    this.activeViolationMarker = null;
  }

  seekToViolation(v: ViolationAlertDto): void {
    this.evidenceError = '';
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'Video for this moment is missing or timing data is unknown. Review the still frame and delivery status.';
      return;
    }
    this.activeViolationMarker = v;
  }
  onAlertClicked(alert: AlertView): void {
    const session = this.students.find(s => s.sessionId === alert.sessionId);
    if (!session) return;
    if (this.selectedSession?.sessionId !== alert.sessionId) this.selectSession(session, alert.raw);
    else this.seekToViolation(alert.raw);
  }

  changeStream(stream: EvidenceStream): void {
    if (!this.selectedSession) return;
    this.activeViolationMarker = null;
    this.evidenceError = '';
    this.player.load(this.selectedSession.sessionId, stream, this.player.hasVideo ? this.player.captureTime : undefined);
  }

  evidenceLabel(status: string): string { return ({Pending: 'Awaiting upload',Delivered: 'Recordings delivered',Partial: 'Incomplete recordings',Unknown: 'Completeness unknown',Expired: 'Retention period expired'} as Record<string,string>)[status] || 'Completeness unknown'; }
  decideAppeal(id: number, allow: boolean): void {
    const notes = prompt(allow ? 'Reason for allowing continuation' : 'Reason for failing this exam and closing access');
    this.decisions.decide(id, allow, notes ?? '');
  }

  terminateSelected(): void {
    if (!this.selectedSession || !confirm('Stop this attempt? Answers and evidence will remain in the system.')) return;
    this.decisions.terminate(this.selectedSession.sessionId);
  }

  private clearPreview(): void {
    this.previewRequest?.unsubscribe();
    this.finalPreviewLoaded = false;
    if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
    this.previewUrl = '';
    this.previewCapturedAt = '';
  }

  refreshPreview(): void {
    const session = this.selectedSession;
    if (!session || (session.isFinished && this.finalPreviewLoaded)) return;
    if (this.previewRequest && !this.previewRequest.closed) return;
    const id = session.sessionId;
    this.previewRequest = this.sessionService.getPreview(id).pipe(takeUntil(this.destroyed)).subscribe({
      next: response => {
        if (this.selectedSession?.sessionId !== id || !response.body) return;
        if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
        this.previewUrl = URL.createObjectURL(response.body);
        this.previewCapturedAt = response.headers.get('X-Captured-At') || '';
        // A request started before submission must not suppress the final refresh.
        this.finalPreviewLoaded = !!session.isFinished;
        this.cdr.detectChanges();
      },
      error: () => { /* Retry on the next tick, including the final frame. */ }
    });
  }

  formatTime(sec: number): string {
    const total = Math.floor(sec || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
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
      'micro_earpiece': '🎧 Micro-earpiece in ear',
      'earphone_detected': '🎧 Headphones detected',
      'looking_away_left': '👀 Head turned left',
      'looking_away_right': '👀 Head turned right',
      'looking_down': '⬇️ Head tilted down',
      'looking_away': '👀 Looking away',
      'multiple_faces': 'Multiple faces detected: check the context',
      'face_missing': '🚫 Face not recognized in the frame',
      'voice_detected': '🎙️ Speech activity',
      'voice_activity': '🎙️ Speech activity',
      'background_noise': '🔊 Background noise',
      'app_switched': '💻 Window switching',
      'prohibited_app': '🛑 Prohibited program (Discord/Telegram etc)',
      'discord_detected': '🛑 Discord in the background',
      'telegram_detected': '🛑 Telegram in the background',
      'remote_control': '⚠️ Remote access (AnyDesk/TeamViewer)',
      'virtual_machine': '🖥️ Running in a virtual machine (VM)',
      'vm_detected': '🖥️ Virtual machine (VM)',
      'spoofed_process': '⚙️ Attempt to disguise a process (Spoofing)',
      'virtual_camera': '📹 Virtual camera (OBS/ManyCam)',
      'multiple_monitors': '🖥️ Multiple monitors connected'
    };
    return map[type] || `⚠️ ${type}`;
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
}
