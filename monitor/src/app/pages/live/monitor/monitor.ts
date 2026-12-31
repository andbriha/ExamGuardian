import { EventDecision } from './event-decision';
import { nextObservation } from '../../../review/observation-review';
import { ExtensionDecision } from './extension-decision';
import { Confirmation } from '../../../confirmation';
import { RecordingContext } from '../../../services/recording-context';

import { AttemptEvents } from './attempt-events';
import { SessionRail } from './session-rail';
import { ReportsHubComponent } from '../../archive/reports-hub/reports-hub';
import { getViolationLabel } from '../../../services/observation-presentation';
import { EvidencePlayer } from '../../../services/evidence-player';
import { Component, ElementRef, OnInit, OnDestroy, ViewChild, ChangeDetectorRef } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';

import { ExamService, ExamDto, ExtendExamTimeResultDto, EnvironmentOverrideDto, OverrideStudentDto } from '../../../services/exam.service';
import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { Subject, Subscription, map, takeUntil } from 'rxjs';
import { PendingAdmissionRequest, SessionService } from '../../../services/session.service';

import { AlertQueue, AlertView } from './alert-queue';
import { AttemptDecisions } from './attempt-decisions';
import { compareSessions, liveRoster, StudentSessionView, sessionFilters, SessionFilter } from './live-roster';

@Component({
  selector: 'app-monitor',
  standalone: true,
  imports: [EventDecision, SessionRail, AttemptEvents, ReportsHubComponent, ExtensionDecision, Confirmation, CommonModule, FormsModule, RecordingContext],
  templateUrl: './monitor.html',
  styleUrl: './monitor.css'
})
export class MonitorComponent implements OnInit, OnDestroy {
  @ViewChild(Confirmation) private confirmation!: Confirmation;
  @ViewChild('decisionDialog') dialog!: ElementRef<HTMLDialogElement>;
  @ViewChild(ReportsHubComponent) review?: ReportsHubComponent;
  @ViewChild('attempt') attempt?: ElementRef<HTMLElement>;
  decisionAttemptId?: number;
  savedMessage = '';
  switchMessage = '';
  refreshedAt?: Date;
  observationError = '';
  showQueue = false;

  @ViewChild(RecordingContext) context?: RecordingContext;
  @ViewChild(EventDecision) eventDecision?: EventDecision;
  @ViewChild(ExtensionDecision) extension?: ExtensionDecision;

  examId: string | null = null;
  exam: ExamDto | null = null;
  
  students: StudentSessionView[] = [];
  sessionSearch = '';

  sessionFilter: SessionFilter = 'all';
  readonly filters: {key: SessionFilter; label: string}[] = [
    {key: 'all', label: 'All attempts'}, {key: 'resume', label: 'Requests'},
    {key: 'connection', label: 'Connection'}, {key: 'review', label: 'Evidence to review'},
    {key: 'delivery', label: 'Check uploads'}, {key: 'decision', label: 'Marks & decisions'},
  ];
  counts = { connection: 0, decision: 0, all: 0, resume: 0, delivery: 0, review: 0 };

  filterSessions(filter: SessionFilter) {
    this.showQueue = false;
    this.sessionFilter = filter;
    this.sessionSearch = '';
    const matches = this.matchingSessions;
    if (matches.length) {
      const selected = matches.find(s => s.sessionId === this.selectedSession?.sessionId);
      this.choose(selected ?? matches[0]);
    }
  }

  get matchingSessions() {
    const query = this.sessionSearch.trim().toLowerCase();
    const sessions = this.students.filter(sessionFilters[this.sessionFilter]);
    if (!query) return sessions;
    return sessions.filter(s =>
      s.name.toLowerCase().includes(query) || String(s.sessionId) === query.replace(/^#/, '')
    );
  }
  get nextSession() {
    const matches = this.matchingSessions;
    const index = matches.findIndex(s => s.sessionId === this.selectedSession?.sessionId);
    return matches[index + 1] ?? (index > 0 ? matches[0] : undefined);
  }

  get outsideFilter() {
    return !this.showQueue && this.selectedSession &&
      !this.matchingSessions.some(s => s.sessionId === this.selectedSession?.sessionId);
  }

  choose(st: StudentSessionView, target?: ViolationAlertDto) {
    const current = this.selectedSession;
    if (current?.sessionId === st.sessionId) {
      if (target) this.seekToViolation(target);
      this.focusAttempt();
      return;
    }

    const change = () => {
      if (this.selectedSession?.sessionId !== current?.sessionId) return;
      const latest = this.students.find(s => s.sessionId === st.sessionId);
      if (!latest) return;
      this.selectSession(latest, target);
      this.focusAttempt();
    };

    const journal = this.context?.journal;
    if (this.extension?.saving() || journal?.deciding() || this.decisions.saving) {
      this.switchMessage = 'Wait for the decision to finish saving before switching attempts.';
      return;
    }
    if (this.extension?.reason.trim() || journal?.hasDraft) {
      this.confirmation.ask({
        title: 'Switch attempts?',
        message: 'Unsaved decision notes for ' + current?.name + ' (#' + current?.sessionId + ') will be lost.',
        action: 'Discard and switch', destructive: true
      }, change);
      return;
    }
    change();
  }

  private focusAttempt() {
    const el = this.attempt?.nativeElement;
    if (!el) return;
    el.focus({preventScroll: true});
    if (el.getBoundingClientRect().top < 0 || window.matchMedia('(max-width: 800px)').matches)
      el.scrollIntoView({block: 'start'});
  }

  pausePlayback() {
    if (this.context?.playing) this.context.toggle();
  }

  reviewEvent(event: ViolationAlertDto) {
    const session = this.selectedSession;
    if (!session || session.sessionId !== event.examSessionId || this.rosterError) return;
    this.savedMessage = '';
    this.pausePlayback();
    this.eventDecision?.open(event, session.name);
  }

  eventSaved({event, advance}: {event: ViolationAlertDto; advance: boolean}) {
    this.observationsRequest?.unsubscribe();
    if (event.examSessionId === this.selectedSession?.sessionId) {
      this.savedMessage = 'Observation #' + event.id + ' saved for attempt #' + event.examSessionId + '.';
      this.sessionViolations = this.sessionViolations.map(row => row.id === event.id ? event : row);
      this.activeViolationMarker = event;
      if (advance) {
        const next = nextObservation(this.sessionViolations, event);
        if (next) this.seekToViolation(next);
        else this.savedMessage += ' No new observations in this attempt.';
      }
    }
    this.reloadAfterDecision();
  }

  openDecision() {
    if (!this.selectedSession?.isFinished || this.rosterError || this.decisionAttemptId) return;
    this.savedMessage = '';
    this.pausePlayback();
    this.decisionAttemptId = this.selectedSession.sessionId;
    this.dialog.nativeElement.showModal();
  }

  escapeReview(event: Event) {
    if ((event.target as HTMLElement).closest('dialog') !== this.dialog.nativeElement) return;
    event.preventDefault();
    this.review?.returnToReport();
  }

  closeDecision(saved: boolean) {
    if (saved) this.savedMessage = 'Decision saved for attempt #' + this.decisionAttemptId + '.';
    this.dialog.nativeElement.close();
    this.decisionAttemptId = undefined;
    this.reloadAfterDecision();
  }

  selectedSession: StudentSessionView | null = null;
  readonly queue: AlertQueue;
  readonly decisions: AttemptDecisions;
  rosterError = '';

  overrides: EnvironmentOverrideDto[] = [];
  overrideStudents: OverrideStudentDto[] = [];
  overrideStudentId = '';
  overrideScopes: Record<'vm' | 'displays' | 'camera' | 'programs', boolean> = {
    vm: false,
    displays: false,
    camera: false,
    programs: false,
  };
  readonly overrideScopeKeys: ('vm' | 'displays' | 'camera' | 'programs')[] = ['vm', 'displays', 'camera', 'programs'];
  overrideReason = '';
  overrideSaving = false;
  overrideError = '';

  pendingAdmissions: PendingAdmissionRequest[] = [];
  activeAdmission: PendingAdmissionRequest | null = null;
  admissionLivePhotoUrl: string | null = null;
  admissionRefPhotoUrl: string | null = null;
  admissionRefMissing = false;
  admissionLiveLoaded = false;
  admissionReferenceLoaded = false;
  admissionBasis = '';
  private operationId = '';
  extensionResult?: ExtendExamTimeResultDto;

  sessionName(id: number): string {
    return this.students.find(s => s.sessionId === id)?.name || ('Attempt #' + id);
  }

  get canApprove(): boolean {
    return this.admissionLiveLoaded && this.admissionReferenceLoaded && !!this.admissionBasis;
  }

  reloadAdmission(req: PendingAdmissionRequest) {
    const notes = this.admissionNotes;
    this.closeAdmissionReview();
    this.reviewAdmission(req);
    this.admissionNotes = notes;
  }
  admissionNotes = '';
  admissionSaving = false;
  admissionError = '';

  showGroupExtend = false;
  groupExtendMinutes = 5;
  groupExtendReason = '';
  groupExtendSaving = false;
  groupExtendError = '';

  get activeSessionCount(): number {
    return this.students.filter(s => !s.isFinished).length;
  }

  toggleGroupExtend() {
    if (this.groupExtendSaving) return;
    this.showGroupExtend = !this.showGroupExtend;
    if (this.showGroupExtend) this.operationId = crypto.randomUUID();
    this.groupExtendError = '';
  }

  applyGroupExtension() {
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    const reason = this.groupExtendReason.trim();
    if (isNaN(numId) || this.groupExtendSaving) return;
    if (!Number.isInteger(this.groupExtendMinutes) || this.groupExtendMinutes < 1 || this.groupExtendMinutes > 30) {
      this.groupExtendError = 'Enter a whole number of minutes between 1 and 30.';
      return;
    }
    if (!reason) {
      this.groupExtendError = 'Enter a brief reason for extending active attempts.';
      return;
    }
    this.groupExtendSaving = true;
    this.groupExtendError = '';
    this.examService.extendTime(numId, this.groupExtendMinutes, reason, this.operationId ||= crypto.randomUUID()).pipe(takeUntil(this.destroyed)).subscribe({
      next: (res) => {
        this.groupExtendSaving = false;
        this.extensionResult = res;
        this.operationId = '';
        this.showGroupExtend = false;
        this.groupExtendReason = '';
        this.savedMessage = `Added +${res.addedMinutes} min to ${res.updatedSessions} active attempt(s). Running student timers update automatically.`;
        this.loadSessions(numId);
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.groupExtendSaving = false;
        this.groupExtendError = err.error?.message || 'Could not extend active attempts.';
        this.cdr.detectChanges();
      }
    });
  }

  // Video & Timeline states
  sessionViolations: ViolationAlertDto[] = [];
  readonly player: EvidencePlayer;
  activeViolationMarker: ViolationAlertDto | null = null;
  
  evidenceError = '';
  private initialSessionId: number | null = null;
  linkedView?: 'camera' | 'desk';
  private readonly destroyed = new Subject<void>();
  private observationsRequest?: Subscription;
  private rosterRequest?: Subscription;
  private admissionRequest?: Subscription;
  private admissionPhotosSub?: Subscription;
  private pollInterval?: ReturnType<typeof setInterval>;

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
    this.closeAdmissionReview();
    this.player.clear();
    this.destroyed.next(); this.destroyed.complete();
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
    }
  }

  loadData() {
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    if (!isNaN(numId)) {
      this.loadOverrides(numId);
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
    this.switchMessage = '';
    // An earlier poll can still contain the pre-decision status.
    this.rosterRequest?.unsubscribe();
    this.loadSessions(Number(this.examId));
  }

  private loadSessions(examIdNum: number): void {
    this.loadPendingAdmissions(examIdNum);
    if (this.rosterRequest && !this.rosterRequest.closed) return;
    this.rosterRequest = this.sessionService.getLiveAttempts(examIdNum).pipe(takeUntil(this.destroyed)).subscribe({
      next: (sessions) => {
        this.rosterError = '';
        this.refreshedAt = new Date();
        this.students = liveRoster(sessions, examIdNum).sort(compareSessions);
        for (const {key} of this.filters) this.counts[key] = this.students.filter(sessionFilters[key]).length;
        this.counts.resume += this.pendingAdmissions.length;
        this.queue.setExamId(examIdNum > 0 ? examIdNum : undefined);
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

  private loadPendingAdmissions(examIdNum: number): void {
    if (!examIdNum || !this.sessionService?.pendingAdmissionRequests) return;
    this.admissionRequest?.unsubscribe();
    this.admissionRequest = this.sessionService.pendingAdmissionRequests(examIdNum)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: (rows) => {
          this.pendingAdmissions = rows ?? [];
          if (this.activeAdmission && !this.pendingAdmissions.some(r => r.id === this.activeAdmission?.id)) {
            this.closeAdmissionReview();
          }
          this.counts.resume = this.students.filter(sessionFilters.resume).length + this.pendingAdmissions.length;
          this.cdr.detectChanges();
        },
        error: () => { /* keep last known pending list */ },
      });
  }

  reviewAdmission(req: PendingAdmissionRequest): void {
    if (this.activeAdmission?.id === req.id) {
      this.closeAdmissionReview();
      return;
    }
    this.closeAdmissionReview();
    this.activeAdmission = req;
    this.admissionNotes = '';
    this.admissionError = '';
    this.admissionRefMissing = !req.hasReferencePhoto && !req.openingReview;

    const sub = new Subscription();
    this.admissionPhotosSub = sub;
    if (this.sessionService?.admissionRequestPhoto) {
      sub.add(this.sessionService.admissionRequestPhoto(req.id).pipe(takeUntil(this.destroyed)).subscribe({
        next: blob => {
          if (this.activeAdmission?.id !== req.id) return;
          this.admissionLivePhotoUrl = URL.createObjectURL(blob);
          this.cdr.detectChanges();
        },
        error: () => {
          if (this.activeAdmission?.id !== req.id) return;
          this.admissionError = 'Could not load the student check-in photo.';
          this.cdr.detectChanges();
        }
      }));
    }
    if (this.sessionService?.admissionRequestPhotoWithSource || this.sessionService?.admissionRequestPhoto) {
      const face$ = this.sessionService.admissionRequestPhotoWithSource
        ? this.sessionService.admissionRequestPhotoWithSource(req.id, 'face')
        : this.sessionService.admissionRequestPhoto(req.id, 'face').pipe(map(blob => ({ blob, source: null as string | null })));
      sub.add(face$.pipe(takeUntil(this.destroyed)).subscribe({
        next: ({ blob, source }) => {
          if (this.activeAdmission?.id !== req.id) return;
          if (!!req.openingReview !== (source === 'reviewed')) {
            this.admissionError = 'The review changed. Reopen the request to compare both photos.';
            this.cdr.detectChanges();
            return;
          }
          if (source === 'camera') {
            this.admissionRefMissing = true;
            if (this.admissionBasis === 'Profile') this.admissionBasis = '';
          } else if (source === 'profile') {
            this.admissionRefMissing = false;
          }
          if (this.admissionRefPhotoUrl) {
            URL.revokeObjectURL(this.admissionRefPhotoUrl);
          }
          this.admissionRefPhotoUrl = URL.createObjectURL(blob);
          this.cdr.detectChanges();
        },
        error: () => {
          if (this.activeAdmission?.id !== req.id) return;
          this.admissionError = 'Could not load the comparison photo. Retry before approving.';
          this.cdr.detectChanges();
        }
      }));
    }
    this.cdr.detectChanges();
  }

  closeAdmissionReview(): void {
    this.admissionPhotosSub?.unsubscribe();
    this.admissionPhotosSub = undefined;
    if (this.admissionLivePhotoUrl) {
      URL.revokeObjectURL(this.admissionLivePhotoUrl);
      this.admissionLivePhotoUrl = null;
    }
    if (this.admissionRefPhotoUrl) {
      URL.revokeObjectURL(this.admissionRefPhotoUrl);
      this.admissionRefPhotoUrl = null;
    }
    this.admissionLiveLoaded = this.admissionReferenceLoaded = false;
    this.admissionBasis = '';
    this.activeAdmission = null;
    this.admissionNotes = '';
    this.admissionError = '';
    this.admissionRefMissing = false;
  }

  decideAdmission(approve: boolean): void {
    const req = this.activeAdmission;
    const notes = this.admissionNotes.trim();
    if (!req || !notes || (approve && !this.canApprove) || this.admissionSaving || !this.sessionService?.decideAdmissionRequest) return;
    this.admissionSaving = true;
    this.admissionError = '';
    this.sessionService.decideAdmissionRequest(req.id, approve, notes, this.admissionBasis).pipe(takeUntil(this.destroyed)).subscribe({
      next: () => {
        this.admissionSaving = false;
        this.savedMessage = (approve ? 'Manual check-in approved for ' : 'Manual check-in denied for ') + req.studentName + '.';
        this.closeAdmissionReview();
        this.reloadAfterDecision();
      },
      error: err => {
        this.admissionSaving = false;
        this.admissionError = err?.error?.message || 'Could not save check-in decision.';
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
      if (!this.extension?.saving() && !this.context?.journal?.deciding() && !this.decisions.saving)
        this.switchMessage = '';
      this.refreshSelectedEvidence();
      return;
    }

    const next = this.initialSessionId == null ? this.matchingSessions[0]
      : this.students.find(s => s.sessionId === this.initialSessionId);
    if (next) {
      this.selectSession(next);
      return;
    }

    if (this.initialSessionId != null) this.rosterError = 'The requested attempt is unavailable. Select a session to continue.';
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
    this.savedMessage = '';
    this.switchMessage = '';
    this.observationError = '';
    this.selectedSession = st;
    this.decisions.select(st.sessionId);
    this.sessionViolations = [];
    this.activeViolationMarker = target ?? null;
    const linked = st.sessionId === this.initialSessionId && !target;
    const params = linked ? this.route.snapshot.queryParamMap : null;
    const stream = params?.get('stream');
    this.linkedView = stream === 'camera' || stream === 'desk' ? stream : undefined;
    const at = Number(params?.get('at') ?? NaN);
    const start = linked && Number.isFinite(at) && at >= 0 && at <= 86400 ? at : undefined;
    this.initialSessionId = null;
    if (params?.get('late') === '1' && st.lateAnswerCount) {
      setTimeout(() => {
        if (this.selectedSession?.sessionId === st.sessionId) this.context?.showJournal(true);
      });
    }
    if (st.proctoring?.faceCamera === 'Off' && !st.proctoring.recordScreen) this.player.clear();
    else this.player.load(st.sessionId, st.proctoring?.faceCamera === 'Off' ? 'screen' : 'camera', target?.relativeTimestampSeconds ?? start);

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
          this.observationError = '';
          this.sessionViolations = (events ?? []).filter(v => v.examSessionId === sessionId);
          if (this.activeViolationMarker)
            this.activeViolationMarker = this.sessionViolations.find(v => v.id === this.activeViolationMarker?.id) ?? null;
          this.cdr.detectChanges();
        },
        error: () => {
          this.observationError = 'Could not refresh observations. The timeline may be incomplete.';
          this.cdr.markForCheck();
        },
      });
  }

  seekToViolation(v: ViolationAlertDto): void {
    if (v.examSessionId !== this.selectedSession?.sessionId) return;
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
    this.choose(session, alert.raw);
  }

  evidenceLabel(status: string): string { return ({NotRequired: 'No recording required',Pending: 'Awaiting upload',Delivered: 'Recordings delivered',Partial: 'Incomplete recordings',Unknown: 'Completeness unknown',Expired: 'Retention period expired'} as Record<string,string>)[status] || 'Completeness unknown'; }
  decideAppeal(id: number, allow: boolean): void {
    const request = this.decisions.appeal;
    if (request?.id !== id) return;
    this.confirmation.ask({
      title: allow ? 'Allow continuation?' : 'Fail this exam?',
      message: this.selectedSession?.name + ' (#' + id + ') ' + (allow ? 'can resume this attempt.' : 'will lose access to this exam.'),
      action: allow ? 'Allow continuation' : 'Fail and close access',
      destructive: !allow, reason: true
    }, notes => {
      if (!this.rosterError && id === this.selectedSession?.sessionId && request === this.decisions.appeal) this.decisions.decide(id, allow, notes);
    });
  }

  terminateSelected(): void {
    const student = this.selectedSession;
    if (!student) return;
    this.confirmation.ask({
      title: 'Stop this attempt?',
      message: `Answers and available evidence for ${student.name} (#${student.sessionId}) will be kept.`,
      action: 'Stop attempt', destructive: true
    }, () => {
      if (!this.rosterError && this.selectedSession?.sessionId === student.sessionId && !this.selectedSession.isFinished && !this.selectedSession?.resumeRequested)
        this.decisions.terminate(student.sessionId);
    });
  }

  loadOverrides(examIdNum: number): void {
    if (!examIdNum || !this.examService?.getEnvironmentOverrides) return;
    this.examService.getEnvironmentOverrides(examIdNum).pipe(takeUntil(this.destroyed)).subscribe({
      next: res => {
        this.overrides = res?.overrides ?? [];
        this.overrideStudents = res?.students ?? [];
        this.overrideError = '';
        this.cdr.detectChanges();
      },
      error: () => {
        this.overrideError = 'Could not load environment overrides.';
        this.cdr.detectChanges();
      }
    });
  }

  selectedOverrideScopes(): ('vm' | 'displays' | 'camera' | 'programs')[] {
    return this.overrideScopeKeys.filter(key => this.overrideScopes[key]);
  }

  scopeLabel(scope: string): string {
    return ({
      vm: 'VM / virtualization',
      displays: 'Multiple displays',
      camera: 'Virtual camera check',
      programs: 'Restricted apps / scan',
    } as Record<string, string>)[scope] || scope;
  }

  grantOverride(): void {
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    const scopes = this.selectedOverrideScopes();
    const reason = this.overrideReason.trim();
    if (isNaN(numId) || !this.overrideStudentId || scopes.length === 0 || !reason || this.overrideSaving) return;
    if (!this.examService?.grantEnvironmentOverride) return;
    this.overrideSaving = true;
    this.overrideError = '';
    this.examService.grantEnvironmentOverride(numId, this.overrideStudentId, scopes, reason)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: () => {
          this.overrideSaving = false;
          this.overrideReason = '';
          this.overrideStudentId = '';
          this.overrideScopes = { vm: false, displays: false, camera: false, programs: false };
          this.loadOverrides(numId);
        },
        error: err => {
          this.overrideSaving = false;
          this.overrideError = err?.error?.message || 'Could not save override.';
          this.cdr.detectChanges();
        }
      });
  }

  revokeOverride(studentId: string): void {
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    if (isNaN(numId) || this.overrideSaving || !this.examService?.revokeEnvironmentOverride) return;
    this.overrideSaving = true;
    this.overrideError = '';
    this.examService.revokeEnvironmentOverride(numId, studentId)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: () => {
          this.overrideSaving = false;
          this.loadOverrides(numId);
        },
        error: err => {
          this.overrideSaving = false;
          this.overrideError = err?.error?.message || 'Could not revoke override.';
          this.cdr.detectChanges();
        }
      });
  }

  readonly getViolationLabel = getViolationLabel;
}
