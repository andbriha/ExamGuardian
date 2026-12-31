import { ReviewEvents } from './review-events';
import { ReviewQueue, needsMarks } from './review-queue';
import { ReviewNavigator } from './review-navigator';
import { Confirmation } from '../../../confirmation';
import {
  afterNextRender, ChangeDetectorRef, Component, DestroyRef, EventEmitter, HostListener, inject, Injector,
  Input, OnInit, Output, ViewChild
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subscription } from 'rxjs';
import { printAttempt, verdictLabel } from './attempt-report';
import { RouterModule } from '@angular/router';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GroupResultsComponent } from '../group-results/group-results';
import { GradeExportComponent } from '../grade-export/grade-export';

import { ArchiveCatalog, ReportArchiveService } from '../group-results/report-archive.service';
import { SessionService, ExamSessionDto } from '../../../services/session.service';
import { stamp } from '../../../services/evidence-timeline';
import { recordingReasons } from '../../../review/attempt-tracks';

@Component({
  selector: 'app-reports-hub',
  standalone: true,
  imports: [ReviewEvents, ReviewNavigator, Confirmation, CommonModule, RouterModule, FormsModule, GradeExportComponent, GroupResultsComponent],
  templateUrl: './reports-hub.html',
  styleUrl: './reports-hub.css',
})
export class ReportsHubComponent implements OnInit {
  @Input() attemptId?: number;
  @Output() closed = new EventEmitter<boolean>();
  @ViewChild(Confirmation) private confirmation!: Confirmation;
  private readonly injector = inject(Injector);

  private focusAfterRender(id: string, fallback?: string) {
    afterNextRender(
      () => {
        const target =
          document.getElementById(id) || (fallback && document.getElementById(fallback));
        if (!target) return;
        target.focus({ preventScroll: true });
        const notice = id === 'review-heading' && document.getElementById('review-notice');
        (notice || target).scrollIntoView({ block: 'start' });
      },
      { injector: this.injector },
    );
  }

  private readonly destroyRef = inject(DestroyRef);
  queue?: ReviewQueue;
  queueNotice = '';
  private draftAttemptId?: number;
  private reviewRequest?: Subscription;
  private writtenRequest?: Subscription;
  readonly needsMarks = needsMarks;

  startQueue(queue: ReviewQueue) {
    if (!queue.current || this.reviewLoading || this.reviewSaving) return;
    this.queue = queue;
    this.queueNotice = '';
    this.openReview(String(queue.current.id));
  }

  @HostListener('window:beforeunload', ['$event'])
  warnBeforeClosing(event: BeforeUnloadEvent) {
    if (this.dirty || this.reviewSaving) event.preventDefault();
  }

  canLeave() {
    return !this.reviewSaving && (!this.dirty || window.confirm('Discard unsaved marks and decision notes?'));
  }

  private get dirty() {
    return !!(this.reviewNotes.trim() || this.reviewVerdict || this.recordingChecked ||
      this.acceptIncompleteEvidence || this.hasDraftMarks);
  }

  navigate(index: number) {
    const q = this.queue;
    if (!q || this.reviewSaving || this.reviewLoading || q.index === index) return;
    const move = () => {
      if (this.queue !== q) return;
      if (index === q.items.length) {
        this.finishQueue();
        return;
      }
      if (!q.items[index]) return;
      q.move(index);
      this.queueNotice = '';
      this.openReview(String(q.current.id));
    };
    if (!this.dirty) return move();
    this.confirmation.ask({
      title: 'Leave ' + q.current.name + ' (#' + q.current.id + ')?',
      message: 'Unsaved marks and decision notes will be discarded.',
      action: 'Discard and continue', destructive: true
    }, move);
  }

  private advance(message: string) {
    const q = this.queue!;
    q.saved.add(q.current.id);
    if (q.reachedEnd) {
      this.finishQueue();
      return;
    }
    this.queueNotice = message + ' for ' + q.current.name + ' (#' + q.current.id + ').';
    q.move(q.index + 1);
    this.openReview(String(q.current.id));
  }

  private finishQueue() {
    const q = this.queue!;
    this.queueNotice = '';
    this.queue = undefined;
    this.closeReview();
    this.reviewSuccess = 'End of list · ' + q.saved.size + ' of ' + q.items.length +
      ' saved here. Check the updated roster for remaining work.';
    this.focusAfterRender('review-complete');
    this.loadReports();
    this.gradeExport?.refresh();
    this.cdr.markForCheck();
  }

  @ViewChild(GradeExportComponent) gradeExport?: GradeExportComponent;
  catalog: ArchiveCatalog | null = null;
  review: ExamSessionDto | null = null;
  reviewLoading = false;
  reviewSaving = false;
  needsRecordingCheck = false;
  readonly stamp = stamp;
  readonly clipReasons: Record<string, string> = {
    ...recordingReasons,
    unavailable: 'Analysis unavailable',
  };
  recordingChecked = false;
  acceptIncompleteEvidence = false;
  reviewVerdict = '';
  reviewNotes = '';
  reviewError = '';
  reviewSuccess = '';
  reviewHistory: {
    verdict: string;
    at: string;
    notes?: string;
    reviewerId?: string;
    approvedInterruption?: boolean;
    acceptedWithGap?: boolean;
    scopes?: string[];
    priorStatus?: string;
    lastSeenAt?: string;
    lastCameraAt?: string;
    lastAudioAt?: string;
  }[] = [];

  contactGap(start: string, end: string): string {
    const seconds = Math.round((Date.parse(end) - Date.parse(start)) / 1000);
    if (!Number.isFinite(seconds) || seconds < 0) return 'unknown';
    return Math.floor(seconds / 60) + ' min ' + (seconds % 60) + ' s';
  }

  responses: { id: number; prompt: string; answer: string; maximum: number; mark?: number }[] = [];

  isValidMark(row: { mark?: number; maximum: number }) {
    return (
      typeof row.mark === 'number' &&
      Number.isInteger(row.mark) &&
      row.mark >= 0 &&
      row.mark <= row.maximum
    );
  }

  get writtenPoints() {
    return this.responses.reduce((sum, row) => sum + (this.isValidMark(row) ? row.mark! : 0), 0);
  }

  get writtenMaximum() {
    return this.responses.reduce((sum, row) => sum + row.maximum, 0);
  }

  get gradedCount() {
    return this.responses.filter((row) => this.isValidMark(row)).length;
  }

  get advanceAfterMarks() {
    return this.queue?.lane === 'written';
  }

  get hasDraftMarks() { return this.responses.some(row => row.mark != null); }

  get validMarks() {
    return this.responses.length > 0 && this.gradedCount === this.responses.length;
  }

  confirmMarks() {
    const review = this.review;
    if (!review || !this.validMarks) return;
    this.confirmation.ask({
      title: 'Save final marks?', message: `${this.writtenPoints}/${this.writtenMaximum} written points. Marks for ${review.studentName} (#${review.id}) cannot be edited after saving.`,
      action: 'Save marks'
    }, () => { if (this.review === review) this.gradeWritten(); });
  }

  confirmDecision() {
    if (this.reviewVerdict !== 'Retake') return this.saveReview();
    const review = this.review;
    this.confirmation.ask({
      title: 'Fail this attempt?', message: `${review?.studentName} (#${review?.id}) will permanently lose access to this exam.`,
      action: 'Fail and close access', destructive: true
    }, () => { if (this.review === review && this.reviewVerdict === 'Retake') this.saveReview(); });
  }

  refreshReview() {
    const review = this.review;
    if (!review || this.reviewSaving) return;
    const refresh = () => { if (this.review === review) this.openReview(String(review.id)); };
    if (!this.hasDraftMarks) return refresh();
    this.confirmation.ask({
      title: 'Refresh this attempt?', message: 'Unsaved marks will be discarded.',
      action: 'Discard and refresh', destructive: true
    }, refresh);
  }

  returnToReport() {
    if (this.reviewSaving) return;
    const review = this.review;
    const close = () => {
      if (this.review !== review) return;
      this.reviewError = '';
      this.closeReview();
    };
    if (!this.dirty) return close();
    this.confirmation.ask({
      title: 'Leave this attempt?', message: 'Unsaved marks and decision notes will be discarded.',
      action: 'Discard changes', destructive: true
    }, close);
  }

  gradeWritten() {
    const session = this.review;
    if (!session?.reviewVersion || !this.validMarks || this.reviewSaving || session.lateAnswerCount) return;
    const awards = Object.fromEntries(this.responses.map((r) => [r.id, r.mark!]));
    this.reviewSaving = true;
    this.reviewError = '';
    this.sessionService
      .gradeWritten(session.id, awards, session.reviewVersion)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.reviewSaving = false;
          if (this.advanceAfterMarks) {
            this.advance('Marks saved');
            return;
          }
          this.openReview(String(session.id));
          if (!this.attemptId && !this.queue) this.loadReports();
          if (!this.queue) this.gradeExport?.refresh();
        },
        error: () => {
          this.reviewSaving = false;
          this.focusAfterRender('review-error');
          this.reviewError = 'Could not save marks. Refresh the attempt before trying again.';
          this.cdr.markForCheck();
        },
      });
  }

  openReview(id: string) {
    if (this.reviewSaving || this.reviewLoading) return;
    this.reviewSuccess = '';
    const sameAttempt = this.draftAttemptId === Number(id);
    this.draftAttemptId = Number(id);
    this.needsRecordingCheck = this.recordingChecked = this.acceptIncompleteEvidence = false;
    if (!sameAttempt) {
      this.reviewNotes = '';
      this.reviewVerdict = '';
    }
    this.reviewRequest?.unsubscribe();
    this.writtenRequest?.unsubscribe();
    this.responses = [];
    this.review = null;
    this.reviewLoading = true;
    this.reviewError = '';
    this.reviewRequest = this.sessionService
      .getById(Number(id))
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (session) => {
          if (session.id !== Number(id)) {
            this.reviewLoading = false;
            this.reviewError = 'Unexpected attempt. Refresh before continuing.';
            this.cdr.markForCheck();
            return;
          }
          this.review = session;
          const checklist = session.recordingReview;
          this.needsRecordingCheck = !!(checklist?.interruption || checklist?.clips.length);
          this.reviewLoading = false;
          this.responses = [];
          if (needsMarks(session) && !session.lateAnswerCount) {
            this.writtenRequest = this.sessionService
              .written(session.id)
              .pipe(takeUntilDestroyed(this.destroyRef))
              .subscribe({
                next: (rows) => {
                  if (this.review !== session) return;
                  this.responses = rows;
                  if (!rows.length) this.reviewError = 'The grading status changed. Refresh the attempt.';
                  this.cdr.markForCheck();
                },
                error: () => {
                  if (this.review !== session) return;
                  this.reviewError = 'Could not load written responses. Refresh the attempt.';
                  this.cdr.markForCheck();
                },
              });
          }
          this.focusAfterRender('review-heading');
          try {
            const history = JSON.parse(session.integrityHistoryJson || '[]');
            this.reviewHistory = Array.isArray(history) ? history.slice().reverse() : [];
          } catch {
            this.reviewHistory = [];
          }
          this.cdr.markForCheck();
        },
        error: () => {
          this.reviewError = 'Could not refresh attempt status.';
          this.reviewLoading = false;
          this.cdr.markForCheck();
        },
      });
  }
  closeReview() {
    if (this.attemptId) {
      this.closed.emit(!!this.reviewSuccess);
      return;
    }
    const id = this.review?.id;
    this.draftAttemptId = undefined;
    this.reviewRequest?.unsubscribe();
    this.writtenRequest?.unsubscribe();
    this.reviewLoading = false;
    if (this.queue) {
      this.queue = undefined;
      this.queueNotice = '';
      this.loadReports();
      this.gradeExport?.refresh();
    }
    this.review = null;
    this.responses = [];
    this.reviewNotes = this.reviewVerdict = '';
    this.recordingChecked = this.acceptIncompleteEvidence = false;
    this.focusAfterRender('review-attempt-' + id, 'report-title');
  }
  evidenceLabel(status: string): string {
    return (
      (
        {
          NotRequired: 'No recording required', Delivered: 'Fully delivered',
          Pending: 'Awaiting delivery',
          Partial: 'Partially delivered',
          Unknown: 'Unknown status',
          Expired: 'Retention period expired',
        } as Record<string, string>
      )[status] || status
    );
  }
  get hasResumed(): boolean {
    return this.reviewHistory.some((entry) => entry.verdict === 'Resumed');
  }
  get hasUnresolvedInterruption(): boolean {
    return this.reviewHistory.some((entry) => entry.verdict === 'InterruptionUnresolved');
  }
  get hasLateEvidenceAfterVerdict(): boolean {
    const s = this.review;
    if (!s || !['Accepted', 'Rejected', 'Retake'].includes(s.integrityVerdict)) return false;
    const finalizedAt = this.reviewHistory.find((entry) =>
      ['Accepted', 'Rejected', 'Retake'].includes(entry.verdict)
    )?.at;
    const baseline = finalizedAt ? Date.parse(finalizedAt) : Date.parse(s.integrityReviewedAt || '');
    return this.reviewHistory.some((entry) => {
      if (entry.verdict !== 'LateEvidenceReceived') return false;
      const at = Date.parse(entry.at);
      return Number.isFinite(baseline) && Number.isFinite(at) ? at >= baseline : true;
    });
  }
  get hasIncompleteEvidence(): boolean {
    return !!this.review && !['Delivered', 'Expired', 'NotRequired'].includes(this.review.evidenceStatus);
  }

  reviewBlock(verdict: string): string {
    if (!['Accepted', 'Rejected', 'Inconclusive', 'Retake'].includes(verdict))
      return 'Select a verdict after reviewing the evidence.';
    const s = this.review;
    if (s?.lateAnswerCount && verdict !== 'Retake') return 'Review late answers and refresh the attempt before deciding.';
    if (
      verdict === 'Accepted' &&
      s &&
      ['PendingGrading', 'TimedOutPendingGrading'].includes(s.status)
    )
      return 'Grade written responses before accepting this attempt.';
    if (verdict === 'Accepted' && s?.identityVerificationSkipped)
      return 'DEV: identity verification skipped. The result cannot be approved or exported.';
    if (verdict === 'Accepted' && s?.recordingReview?.pending)
      return 'Recording analysis is in progress. Refresh attempt status before accepting.';
    if (verdict === 'Accepted' && this.needsRecordingCheck && !this.recordingChecked)
      return 'Confirm the recording check.';
    if (s?.integrityVerdict === 'Retake') return 'Access to this exam is already closed.';
    if (!s?.isFinished) return 'Finish the attempt first.';
    if (verdict === 'Accepted' && s.evidenceStatus === 'Expired')
      return 'Evidence expired before review and cannot be accepted.';
    if (verdict === 'Accepted' && this.hasIncompleteEvidence && !this.acceptIncompleteEvidence)
      return 'Evidence delivery is incomplete. Confirm accepting a documented recording gap or select Insufficient evidence.';
    const blockingPending = s.blockingPendingObservationCount ?? s.pendingObservationCount ?? 0;
    if (
      verdict === 'Accepted' &&
      blockingPending + (s.confirmedObservationCount ?? 0) > 0
    )
      return 'Review all warning and intervention signals: acceptance requires Recognition error or Event occurred without a violation decisions.';
    if (verdict === 'Rejected' && !(s.confirmedObservationCount! > 0))
      return 'First confirm at least one signal in the session evidence.';
    return '';
  }
  saveReview() {
    if (
      !this.review ||
      this.reviewSaving ||
      this.hasDraftMarks ||
      this.reviewBlock(this.reviewVerdict) ||
      !this.reviewNotes.trim()
    )
      return;
    this.reviewSaving = true;
    this.reviewError = '';
    this.sessionService
      .review(
        this.review.id,
        this.reviewVerdict,
        this.reviewNotes.trim(),
        this.review.reviewVersion,
        this.recordingChecked,
        this.acceptIncompleteEvidence,
        this.review.recordingReview?.version,
      )
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.reviewSaving = false;
          if (this.queue) {
            this.advance('Decision saved');
            return;
          }
          this.reviewSuccess = 'Decision saved.';
          this.closeReview();
          if (!this.attemptId) this.loadReports();
          this.gradeExport?.refresh();
        },
        error: (error) => {
          this.reviewSaving = false;
          this.needsRecordingCheck ||= error.error?.code === 'check_recording';
          this.recordingChecked = false;
          this.focusAfterRender('review-error');
          this.reviewError =
            error.error?.message || 'Could not save the decision. Refresh attempt status.';
          this.cdr.markForCheck();
        },
      });
  }
  isLoading = true;
  errorMessage = '';

  constructor(
    private archive: ReportArchiveService,
    private sessionService: SessionService,
    private cdr: ChangeDetectorRef,
  ) {}

  ngOnInit() {
    if (this.attemptId) {
      this.isLoading = false;
      this.openReview(String(this.attemptId));
      return;
    }
    this.loadReports();
  }

  private reportRequest?: Subscription;
  readonly verdictLabel = verdictLabel;
  printError = '';
  downloadReport(attempt: ExamSessionDto) {
    this.printError = attempt.isFinished && !printAttempt(attempt)
      ? 'Allow pop-ups for this site to open the printable report.' : '';
  }

  loadReports(): void {
    this.reportRequest?.unsubscribe();
    this.errorMessage = '';
    this.isLoading = true;
    this.reportRequest = this.archive
      .catalog()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (catalog) => {
          this.catalog = catalog;
          this.isLoading = false;
          this.cdr.markForCheck();
        },
        error: () => {
          this.catalog = null;
          this.errorMessage = 'Could not retrieve the session archive. Try again.';
          this.isLoading = false;
          this.cdr.markForCheck();
        },
      });
  }
}
