import { DestroyRef, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, forkJoin, Subscription, throwError } from 'rxjs';
import { printAttempt, verdictLabel } from './attempt-report';
import { RouterModule } from '@angular/router';
import { Component, OnInit, ChangeDetectorRef, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GroupResultsComponent } from '../group-results/group-results';
import { GradeExportComponent } from '../grade-export/grade-export';

import { ExamService, ExamDto } from '../../../services/exam.service';
import { SessionService, ExamSessionDto } from '../../../services/session.service';

@Component({
  selector: 'app-reports-hub',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, GradeExportComponent, GroupResultsComponent],
  templateUrl: './reports-hub.html',
  styleUrl: './reports-hub.css'
})
export class ReportsHubComponent implements OnInit {
  private readonly destroyRef = inject(DestroyRef);
  @ViewChild(GradeExportComponent) gradeExport?: GradeExportComponent;
  exams: ExamDto[] = [];
  sessions: ExamSessionDto[] = [];
  review: ExamSessionDto | null = null;
  reviewLoading = false;
  reviewSaving = false;
  needsRecordingCheck = false;
  recordingChecked = false;
  reviewVerdict = '';
  reviewNotes = '';
  reviewError = '';
  reviewSuccess = '';
  reviewHistory: {
    verdict: string; at: string; notes?: string; reviewerId?: string;
    approvedInterruption?: boolean; lastSeenAt?: string; lastCameraAt?: string; lastAudioAt?: string;
  }[] = [];

  contactGap(start: string, end: string): string {
    const seconds = Math.round((Date.parse(end) - Date.parse(start)) / 1000);
    if (!Number.isFinite(seconds) || seconds < 0) return 'unknown';
    return Math.floor(seconds / 60) + ' min ' + seconds % 60 + ' s';
  }

  openReview(id: string) {
    if (this.reviewSaving || this.reviewLoading) return;
    this.reviewSuccess = '';
    const sameAttempt = this.review?.id === Number(id);
    this.needsRecordingCheck = this.recordingChecked = false;
    if (!sameAttempt) { this.reviewNotes = ''; this.reviewVerdict = ''; }
    this.review = null; this.reviewLoading = true; this.reviewError = '';
    this.sessionService.getById(Number(id)).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: session => {
        this.review = session; this.reviewLoading = false;
        setTimeout(() => document.getElementById('review-heading')?.scrollIntoView({behavior: 'smooth', block: 'start'}));
        try { const history = JSON.parse(session.integrityHistoryJson || '[]'); this.reviewHistory = Array.isArray(history) ? history.slice().reverse() : []; }
        catch { this.reviewHistory = []; }
        this.cdr.markForCheck();
      },
      error: () => { this.reviewError = 'Не вдалося оновити стан спроби.'; this.reviewLoading = false; this.cdr.markForCheck(); }
    });
  }
  closeReview() {
    this.review = null;
    document.getElementById('group-results-heading')?.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  evidenceLabel(status: string): string {
    return ({Delivered:'Доставлено повністю',Pending:'Очікується доставка',Partial:'Доставлено частково',Unknown:'Стан невідомий',Expired:'Строк зберігання минув'} as Record<string,string>)[status] || status;
  }
  get hasResumed(): boolean {
    return this.reviewHistory.some(entry => entry.verdict === 'Resumed');
  }

  reviewBlock(verdict: string): string {
    if (!['Accepted','Rejected','Inconclusive','Retake'].includes(verdict)) return 'Оберіть висновок після перевірки матеріалів.';
    const s = this.review;
    if (verdict === 'Accepted' && s?.identityVerificationSkipped) return 'DEV: перевірку особи пропущено. Результат не можна підтвердити або експортувати.';
    if (verdict === 'Accepted' && this.needsRecordingCheck && !this.recordingChecked) return 'Confirm the recording check.';
    if (s?.integrityVerdict === 'Retake') return 'Access to this exam is already closed.';
    if (!s?.isFinished) return 'Спочатку завершіть спробу.';
    if (verdict === 'Accepted' && s.evidenceStatus !== 'Delivered') return 'Дочекайтеся повної доставки доказів або оберіть «Недостатньо доказів».';
    if (verdict === 'Accepted' && ((s.pendingObservationCount ?? 0) + (s.confirmedObservationCount ?? 0) > 0)) return 'Перевірте всі сигнали: для прийняття потрібні рішення «Помилка розпізнавання» або «Подія була, порушення немає».';
    if (verdict === 'Rejected' && !(s.confirmedObservationCount! > 0)) return 'Спочатку підтвердьте хоча б один сигнал у матеріалах сесії.';
    return '';
  }
  saveReview() {
    if (!this.review || this.reviewSaving || this.reviewBlock(this.reviewVerdict) || !this.reviewNotes.trim()) return;
    this.reviewSaving = true; this.reviewError = '';
    this.sessionService.review(this.review.id, this.reviewVerdict, this.reviewNotes.trim(), this.review.reviewVersion, this.recordingChecked).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: () => { this.reviewSaving = false; this.reviewSuccess = 'Рішення збережено.'; this.closeReview(); this.loadReports(); this.gradeExport?.refresh(); },
      error: error => { this.reviewSaving = false;
        this.needsRecordingCheck = error.error?.code === 'check_recording';
        this.recordingChecked = false;
        this.reviewError = error.error?.message || 'Не вдалося зберегти рішення. Оновіть стан спроби.'; this.cdr.markForCheck(); }
    });
  }
  isLoading = true;
  errorMessage = '';

  constructor(
    private examService: ExamService,
    private sessionService: SessionService,
    private cdr: ChangeDetectorRef
  ) {}

  ngOnInit() {
    this.loadReports();
  }

  private reportRequest?: Subscription;
  readonly verdictLabel = verdictLabel;
  readonly downloadReport = printAttempt;

  loadReports(): void {
    this.reportRequest?.unsubscribe();
    this.errorMessage = '';
    this.isLoading = true;
    this.reportRequest = forkJoin({
      sessions: this.sessionService.getAll().pipe(catchError(() => throwError(() => 'Не вдалося отримати архів сесій. Спробуйте повторно.'))),
      exams: this.examService.getAll().pipe(catchError(() => throwError(() => 'Не вдалося завантажити іспити. Оновіть архів.'))),
    }).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: ({sessions, exams}) => {
        this.sessions = sessions;
        this.exams = exams;
        this.isLoading = false;
        this.cdr.markForCheck();
      },
      error: (message: string) => {
        this.sessions = [];
        this.exams = [];
        this.errorMessage = message;
        this.isLoading = false;
        this.cdr.markForCheck();
      }
    });
  }
}
