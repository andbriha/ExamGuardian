import { computed, effect, inject, DestroyRef, input, signal, Component, Input, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ArchiveCatalog, ReportArchiveService } from './report-archive.service';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { timer, switchMap } from 'rxjs';
import { ExamSessionDto } from '../../../services/session.service';
import { GroupResultRow, resultVerdict } from './group-results.model';
import { GroupReportDownloadComponent } from './group-report-download';

@Component({selector: 'app-group-results', standalone: true, imports: [CommonModule, FormsModule, RouterLink, GroupReportDownloadComponent], templateUrl: './group-results.html', styleUrl: './group-results.css'})
export class GroupResultsComponent {
  private archive = inject(ReportArchiveService);
  private destroyRef = inject(DestroyRef);
  readonly catalog = input<ArchiveCatalog | null>(null);
  @Input() busy = false;
  @Output() review = new EventEmitter<string>();
  @Output() report = new EventEmitter<ExamSessionDto>();

  readonly group = signal<string | null>(null);
  readonly examId = signal(0);
  readonly search = signal('');
  readonly pendingOnly = signal(false);

  readonly page = signal(1);
  readonly pageSize = 50;
  readonly loading = signal(false);
  readonly error = signal('');
  readonly exporting = signal(false);
  readonly result = signal<{
    rows: GroupResultRow[]; total: number; finished: number; accepted: number; matched: number;
  } | null>(null);
  readonly verdict = resultVerdict;
  readonly groups = computed(() => this.catalog()?.groups ?? []);
  readonly availableExams = computed(() => {
    const group = this.group();
    const catalog = this.catalog();
    if (group === null || !catalog) return [];
    const attempted = new Set(catalog.history.filter(h => h.group === group).map(h => h.examId));
    return catalog.exams.filter(e => !e.allowedGroup || e.allowedGroup === group || attempted.has(e.id));
  });

  private retry = signal(0);
  private readonly failure = 'Не вдалося завантажити склад груп. Спробуйте ще раз.';

  constructor() {
    effect(onCleanup => {
      this.retry();
      const group = this.group();
      const exam = this.examId();
      const page = this.page();
      const search = this.search();
      const pending = this.pendingOnly();
      this.result.set(null);
      this.error.set('');
      this.loading.set(false);
      if (!this.catalog() || group === null || !exam) return;
      if (!this.groups().includes(group) || !this.availableExams().some(e => e.id === exam)) {
        this.selectGroup();
        return;
      }
      this.loading.set(true);
      const request = () => this.archive.page(group, exam, page, search, pending, this.pageSize);
      const source = search ? timer(250).pipe(switchMap(request)) : request();
      const subscription = source.subscribe({
        next: data => {
          this.loading.set(false);
          if (page > 1 && !data.rows.length) this.page.set(1);
          else this.result.set(data);
        },
        error: () => {
          this.loading.set(false);
          this.error.set(this.failure);
        }
      });
      onCleanup(() => subscription.unsubscribe());
    });
  }

  load() { this.retry.update(value => value + 1); }
  score(s?: ExamSessionDto) {
    if (s && ['PendingGrading', 'TimedOutPendingGrading'].includes(s.status)) return 'Awaiting marks';
    return s?.isFinished && s.scoreCalculated && ['Completed', 'TimedOut'].includes(s.status) ? `${s.score}/100` : '—'; }
  selectGroup() { this.page.set(1); this.examId.set(0); this.search.set(''); this.pendingOnly.set(false); }
  download() {
    const group = this.group();
    const examId = this.examId();
    if (this.busy || this.exporting() || !examId || group === null || !this.result()?.total) return;
    const exam = this.availableExams().find(e => e.id === examId);
    this.exporting.set(true);
    this.archive.exportRows(group, examId, r => [group || 'Без групи',exam?.title || '',String(examId),r.student.fullName,r.student.login,this.score(r.latest),this.verdict(r.latest),String(r.latest?.id || '')])
      .pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
        next: rows => {
          this.exporting.set(false);
          this.saveCsv(examId, [['Група','Іспит','ID іспиту','Студент','Логін','Бал','Висновок','Спроба'], ...rows]);
        },
        error: () => {
          this.exporting.set(false);
          this.error.set(this.failure);
        }
      });
  }

  private saveCsv(examId: number, rows: string[][]) {
    const cell = (value: string) => '"' + (/^[\s]*[=+@-]/.test(value) || /[\t\r\n]/.test(value) ? "'" : '') + value.replace(/"/g, '""') + '"';
    const url = URL.createObjectURL(new Blob(['\uFEFF' + rows.map(r => r.map(cell).join(',')).join('\r\n')], {type:'text/csv;charset=utf-8'}));
    const a = document.createElement('a'); a.href = url; a.download = `group-results-${examId}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}
