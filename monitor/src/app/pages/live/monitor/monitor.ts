import { ExtensionDecision } from './extension-decision';
import { Confirmation } from '../../../confirmation';
import { RecordingContext } from '../../../services/recording-context';

import { deviceContext, confidenceLabel, getViolationLabel, getViolationDetail, observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer } from '../../../services/evidence-player';
import { Component, OnInit, OnDestroy, ViewChild, ChangeDetectorRef } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ExamService, ExamDto } from '../../../services/exam.service';
import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { SessionService } from '../../../services/session.service';

import { AlertQueue, AlertView } from './alert-queue';
import { AttemptDecisions } from './attempt-decisions';
import { liveRoster, StudentSessionView, sessionFilters, SessionFilter } from './live-roster';

@Component({
  selector: 'app-monitor',
  standalone: true,
  imports: [ExtensionDecision, Confirmation, CommonModule, RouterModule, FormsModule, RecordingContext],
  templateUrl: './monitor.html',
  styleUrl: './monitor.css'
})
export class MonitorComponent implements OnInit, OnDestroy {
  @ViewChild(Confirmation) private confirmation!: Confirmation;
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild(RecordingContext) context?: RecordingContext;
  readonly Math = Math;

  examId: string | null = null;
  exam: ExamDto | null = null;
  
  students: StudentSessionView[] = [];
  sessionSearch = '';

  sessionFilter: SessionFilter = 'all';
  readonly filters: {key: SessionFilter; label: string}[] = [
    {key: 'all', label: 'All sessions'}, {key: 'resume', label: 'Resume & extra time'},
    {key: 'delivery', label: 'Check delivery'}, {key: 'review', label: 'Pending review'},
  ];
  counts = { all: 0, resume: 0, delivery: 0, review: 0 };

  filterSessions(filter: SessionFilter) {
    this.sessionFilter = filter;
    const matches = this.matchingSessions;
    if (matches.length && !matches.some(s => s.sessionId === this.selectedSession?.sessionId)) this.selectSession(matches[0]);
  }

  get matchingSessions() {
    const query = this.sessionSearch.trim().toLowerCase();
    const sessions = this.students.filter(sessionFilters[this.sessionFilter]);
    if (!query) return sessions;
    return sessions.filter(s =>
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
      () => this.context?.face?.nativeElement,
      () => { this.context?.sync(); this.cdr.detectChanges(); },
    );
  }

  ngOnInit() {
    this.examId = this.route.snapshot.paramMap.get('id');
    this.initialSessionId = Number(this.route.snapshot.queryParamMap.get("session")) || null;
    this.loadData();
    this.pollInterval = setInterval(() => this.loadSessions(Number(this.examId)), 8000);
  }

  ngOnDestroy() {
    this.player.clear();
    this.destroyed.next(); this.destroyed.complete();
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

  reloadAfterDecision(): void {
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
        for (const {key} of this.filters) this.counts[key] = this.students.filter(sessionFilters[key]).length;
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
      if (current.lateAnswerCount !== this.selectedSession?.lateAnswerCount && current.isFinished)
        this.context?.journal?.refresh();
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
  }

  selectSession(st: StudentSessionView, target?: ViolationAlertDto) {
    this.observationsRequest?.unsubscribe();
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

  seekToViolation(v: ViolationAlertDto): void {
    this.evidenceError = '';
    this.activeViolationMarker = v;
    if (this.context) { this.context.jump({time: v.relativeTimestampSeconds}); return; }
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'Video for this moment is missing or timing data is unknown. Review the still frame and delivery status.';
      return;
    }
  }
  onAlertClicked(alert: AlertView): void {
    const session = this.students.find(s => s.sessionId === alert.sessionId);
    if (!session) return;
    if (this.selectedSession?.sessionId !== alert.sessionId) this.selectSession(session, alert.raw);
    else this.seekToViolation(alert.raw);
  }

  evidenceLabel(status: string): string { return ({Pending: 'Awaiting upload',Delivered: 'Recordings delivered',Partial: 'Incomplete recordings',Unknown: 'Completeness unknown',Expired: 'Retention period expired'} as Record<string,string>)[status] || 'Completeness unknown'; }
  decideAppeal(id: number, allow: boolean): void {
    const request = this.decisions.appeal;
    if (request?.id !== id) return;
    this.confirmation.ask({
      title: allow ? 'Allow continuation?' : 'Fail this exam?',
      message: allow ? 'The student can resume this attempt.' : 'The student will lose access to this exam.',
      action: allow ? 'Allow continuation' : 'Fail and close access',
      destructive: !allow, reason: true
    }, notes => {
      if (!this.rosterError && request === this.decisions.appeal) this.decisions.decide(id, allow, notes);
    });
  }

  terminateSelected(): void {
    const student = this.selectedSession;
    if (!student) return;
    this.confirmation.ask({
      title: 'Stop this attempt?',
      message: `Answers and recordings for ${student.name} will be kept.`,
      action: 'Stop attempt', destructive: true
    }, () => {
      if (!this.rosterError && !this.selectedSession?.isFinished && !this.selectedSession?.resumeRequested)
        this.decisions.terminate(student.sessionId);
    });
  }

  formatTime(sec: number): string {
    const total = Math.floor(sec || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  readonly confidenceLabel = confidenceLabel;
  readonly getViolationLabel = getViolationLabel;
  readonly deviceContext = deviceContext;
  readonly getViolationDetail = getViolationDetail;
}
