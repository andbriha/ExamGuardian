import { computed, input, signal, Component, Input, Output, EventEmitter, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { StudentService, StudentDto } from '../../../services/student.service';
import { ExamDto } from '../../../services/exam.service';
import { ExamSessionDto } from '../../../services/session.service';
import { groupResults, resultVerdict } from './group-results.model';
import { GroupReportDownloadComponent } from './group-report-download';

@Component({selector: 'app-group-results', standalone: true, imports: [CommonModule, FormsModule, RouterLink, GroupReportDownloadComponent], templateUrl: './group-results.html', styleUrl: './group-results.css'})
export class GroupResultsComponent {
  readonly exams = input<ExamDto[]>([]);
  readonly sessions = input<ExamSessionDto[]>([]);
  @Input() busy = false;
  @Output() review = new EventEmitter<string>();
  @Output() report = new EventEmitter<ExamSessionDto>();
  readonly students = signal<StudentDto[]>([]);
  readonly group = signal<string | null>(null);
  readonly examId = signal(0);
  readonly search = signal('');
  readonly pendingOnly = signal(false);

  loading = true; error = ''; verdict = resultVerdict;
  constructor(private service: StudentService, private cdr: ChangeDetectorRef) {}
  ngOnInit() { this.load(); }
  load() {
    this.loading = true; this.error = '';
    this.service.getAll().subscribe({next: students => {this.students.set(students); this.loading = false; this.cdr.markForCheck();}, error: () => {this.error = 'Не вдалося завантажити склад груп. Спробуйте ще раз.'; this.loading = false; this.cdr.markForCheck();}});
  }
  readonly groups = computed(() =>
    [...new Set(this.students().map(s => s.group || ''))].sort((a, b) => a.localeCompare(b))
  );

  readonly availableExams = computed(() => {
    const group = this.group();
    if (group === null) return [];
    const ids = new Set(this.students().filter(s => (s.group || '') === group).map(s => s.id));
    const attempted = new Set<number>();
    for (const session of this.sessions()) {
      if (ids.has(session.studentId)) attempted.add(session.examId);
    }
    return this.exams().filter(e => !e.allowedGroup || e.allowedGroup === group || attempted.has(e.id));
  });

  readonly rows = computed(() => {
    const group = this.group();
    const examId = this.examId();
    return group === null || !examId ? [] : groupResults(this.students(), this.sessions(), group, examId);
  });

  readonly visibleRows = computed(() => {
    const query = this.search().toLowerCase();
    const pending = this.pendingOnly();
    if (!query && !pending) return this.rows();
    return this.rows().filter(({student, latest}) => {
      if (pending && (!latest?.isFinished || latest.integrityVerdict !== 'UnderReview')) return false;
      return !query || (student.fullName + ' ' + student.login).toLowerCase().includes(query);
    });
  });

  readonly finished = computed(() => this.rows().filter(r => r.latest?.isFinished).length);
  readonly accepted = computed(() => this.rows().filter(r =>
    r.latest?.integrityVerdict === 'Accepted' && !r.latest.identityVerificationSkipped
  ).length);

  score(s?: ExamSessionDto) { return s?.isFinished && s.scoreCalculated && ['Completed', 'TimedOut'].includes(s.status) ? `${s.score}/100` : '—'; }
  selectGroup() { this.examId.set(0); this.search.set(''); this.pendingOnly.set(false); }
  download() {
    if (this.busy || !this.examId() || !this.rows().length) return;
    const cell = (value: string) => '"' + (/^[\s]*[=+@-]/.test(value) || /[\t\r\n]/.test(value) ? "'" : '') + value.replace(/"/g, '""') + '"';
    const exam = this.exams().find(e => e.id === this.examId());
    const rows = [['Група','Іспит','ID іспиту','Студент','Логін','Бал','Висновок','Спроба'], ...this.rows().map(r => [this.group() || 'Без групи',exam?.title || '',String(this.examId()),r.student.fullName,r.student.login,this.score(r.latest),this.verdict(r.latest),String(r.latest?.id || '')])];
    const url = URL.createObjectURL(new Blob(['\uFEFF' + rows.map(r => r.map(cell).join(',')).join('\r\n')], {type:'text/csv;charset=utf-8'}));
    const a = document.createElement('a'); a.href = url; a.download = `group-results-${this.examId()}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}
