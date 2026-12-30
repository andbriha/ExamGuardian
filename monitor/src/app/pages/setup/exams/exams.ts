import { Confirmation } from '../../../confirmation';
import { ViewChild, Component, OnInit, OnDestroy, ChangeDetectorRef, Optional } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterModule } from '@angular/router';

import { ExamService } from '../../../services/exam.service';

export interface ExamSummary {
  id: number;
  hasAttempts?: boolean;
  title: string;
  description: string;
  startTime: string;
  timeZoneId?: string;
  durationMinutes: number;
  scheduledEndTime?: string;
  entryWindowMinutes?: number;
  entryClosesUtc?: string;
  activeDeadlineUtc?: string;
  questionsCount: number;
  status: 'draft' | 'upcoming' | 'active' | 'completed';
}

@Component({
  selector: 'app-exams',
  standalone: true,
  imports: [Confirmation, CommonModule, RouterModule],
  templateUrl: './exams-component.html',
  styleUrl: './exams-component.css',
})
export class ExamsComponent implements OnInit, OnDestroy {
  @ViewChild(Confirmation) private confirmation!: Confirmation;
  exams: ExamSummary[] = [];
  readonly filters = [
    { key: 'all', label: 'All' },
    { key: 'draft', label: 'Draft' },
    { key: 'active', label: 'Active' },
    { key: 'upcoming', label: 'Scheduled' },
    { key: 'completed', label: 'Completed' },
  ] as const;
  filter: ExamSummary['status'] | 'all' = 'all';
  query = '';
  notice = '';

  get visibleExams() {
    const term = this.query.trim().toLowerCase();
    return this.exams.filter(
      (exam) =>
        (this.filter === 'all' || exam.status === this.filter) &&
        (exam.title.toLowerCase().includes(term) || String(exam.id) === term.replace(/^#/, '')),
    );
  }

  count(status: typeof this.filter) {
    return status === 'all'
      ? this.exams.length
      : this.exams.filter((e) => e.status === status).length;
  }

  private timer?: ReturnType<typeof setInterval>;
  private clockOffset = 0;
  isLoading = false;
  errorMessage = '';

  constructor(
    private examService: ExamService,
    private cdr: ChangeDetectorRef,
    @Optional() private router?: Router,
  ) {}

  ngOnInit() {
    this.loadExams();
    this.timer = setInterval(() => {
      if (this.updateStatuses()) this.cdr.markForCheck();
    }, 1000);
  }

  ngOnDestroy() {
    if (this.timer) clearInterval(this.timer);
  }
  updateStatuses() {
    const now = Date.now() + this.clockOffset;
    let changed = false;
    for (const exam of this.exams) {
      const start = Date.parse(exam.startTime);
      if (exam.status === 'draft') continue;
      const previous = exam.status;
      exam.status =
        now < start
          ? 'upcoming'
          : now >= this.endTime(exam)
            ? 'completed'
            : 'active';
      if (previous !== exam.status) changed = true;
    }
    return changed;
  }
  private readonly formats = new Map<string, Intl.DateTimeFormat>();

  formatStart(exam: ExamSummary, at = exam.startTime) {
    const timeZone = exam.timeZoneId || 'Europe/Chisinau';
    let format = this.formats.get(timeZone);
    if (!format) {
      format = new Intl.DateTimeFormat('en-GB', {
        timeZone,
        dateStyle: 'short',
        timeStyle: 'short',
      });
      this.formats.set(timeZone, format);
    }
    return format.format(new Date(at));
  }
  private endTime(exam: ExamSummary) {
    const scheduled = exam.scheduledEndTime ? Date.parse(exam.scheduledEndTime)
      : Date.parse(exam.startTime) + exam.durationMinutes * 60000;
    return Math.max(scheduled, exam.activeDeadlineUtc ? Date.parse(exam.activeDeadlineUtc) : 0);
  }

  formatEnd(exam: ExamSummary) {
    return this.formatStart({
      ...exam,
      startTime: new Date(this.endTime(exam)).toISOString(),
    });
  }
  loadExams() {
    this.isLoading = true;
    this.errorMessage = '';

    this.examService.getAll().subscribe({
      next: (data) => {
        this.clockOffset = data[0]?.serverTimeUtc
          ? Date.parse(data[0].serverTimeUtc) - Date.now()
          : 0;
        this.exams = (data || []).map((e) => ({
          id: e.id,
          hasAttempts: e.hasAttempts,
          title: e.title,
          description: e.description ?? '',
          startTime: e.scheduledStartTime ?? e.createdAt ?? '',
          timeZoneId: e.timeZoneId,
          durationMinutes: e.durationMinutes,
          scheduledEndTime: e.scheduledEndTime,
          activeDeadlineUtc: e.activeDeadlineUtc,
          entryWindowMinutes: e.entryWindowMinutes,
          entryClosesUtc: e.entryClosesUtc,
          questionsCount: e.questionCount ?? e.questions?.length ?? 0,
          status: e.isDraft ? 'draft' :
            e.scheduledStartTime && Date.parse(e.scheduledStartTime) > Date.now()
              ? 'upcoming'
              : 'active',
        }));
        this.updateStatuses();
        this.isLoading = false;
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.isLoading = false;
        if (err.status === 401 || err.status === 403) {
          this.errorMessage = 'Sign in as a teacher to manage exams.';
        } else {
          this.errorMessage = 'Error loading exams: ' + (err.error?.message ?? err.message);
        }
        this.exams = [];
        this.cdr.detectChanges();
      },
    });
  }

  duplicateExam(exam: ExamSummary) {
    this.notice = '';
    this.examService.duplicate(exam.id).subscribe({
      next: (copy) => {
        if (this.router) {
          void this.router.navigate(['/edit-exam', copy.id]);
        } else {
          this.notice = `Created copy #${copy.id} (${copy.title}).`;
          this.loadExams();
        }
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.notice = err.error?.message || 'Could not duplicate the exam.';
        this.cdr.markForCheck();
      },
    });
  }

  deleteExam(id: number) {
    this.notice = '';
    this.confirmation.ask({
      title: `Delete exam #${id}?`, message: 'This action cannot be undone.', action: 'Delete exam', destructive: true
    }, () => {
      this.examService.delete(id).subscribe({
        next: () => {
          this.exams = this.exams.filter((e) => e.id !== id);
          this.cdr.detectChanges();
        },
        error: (err) => {
          this.notice = err.error?.message || 'Could not delete the exam.';
          this.cdr.markForCheck();
        },
      });
    });
  }

  async copyLink(id: number) {
    try {
      await navigator.clipboard.writeText(String(id));
      this.notice = 'Exam ID ' + id + ' copied';
    } catch {
      this.notice = 'Clipboard unavailable. Exam ID: ' + id;
    }
    this.cdr.markForCheck();
  }
}
