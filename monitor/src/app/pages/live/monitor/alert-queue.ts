import { computed, signal } from '@angular/core';
import { Observable, takeUntil } from 'rxjs';
import { deviceContext, observationPriority } from '../../../services/observation-presentation';
import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { StudentSessionView } from './live-roster';

export interface AlertView {
  id: string;
  sessionId: number;
  time: string;
  type: string;
  studentName: string;
  conf: number;
  relativeSec: number;
  raw: ViolationAlertDto;
}

const rank = { Intervention: 0, Warning: 1, Observation: 2 };

export class AlertQueue {
  private names = new Map<number, string>();
  private examId?: number;
  private readonly rows = signal<AlertView[]>([]);
  readonly alerts = this.rows.asReadonly();
  error = '';
  updatedAt: Date | null = null;
  loading = false;
  readonly deviceCount = computed(() => this.alerts().filter(a => deviceContext(a.raw.violationType)).length);
  readonly filter = signal('new');
  readonly search = signal('');
  readonly visible = computed(() => {
    const search = this.search().trim().toLocaleLowerCase();
    const filter = this.filter();
    return this.alerts().filter(alert => {
      const waiting = alert.raw.reviewDecision === 'InsufficientEvidence';
      if (filter === 'waiting' && !waiting) return false;
      const device = !!deviceContext(alert.raw.violationType);
      if (filter === 'device' && !device) return false;
      if (filter === 'new' && (waiting || device)) return false;
      return !search || String(alert.sessionId) === search.replace(/^#/, '') || [alert.studentName, alert.type].join(' ').toLocaleLowerCase().includes(search);
    });
  });

  constructor(
    private api: Pick<ViolationService, 'getUnreviewed'>,
    private label: (type: string) => string,
    private destroyed: Observable<void>,
    private changed: () => void,
  ) {}

  setRoster(students: Pick<StudentSessionView, 'sessionId' | 'name'>[]): void {
    this.names = new Map(students.map(s => [s.sessionId, s.name]));
    this.rows.update(rows => rows.filter(a => this.names.has(a.sessionId)));
  }

  setExamId(examId?: number): void {
    this.examId = examId && examId > 0 ? examId : undefined;
  }

  refresh(): void {
    if (this.loading) return;
    this.loading = true;
    const req = this.examId ? this.api.getUnreviewed(this.examId) : this.api.getUnreviewed();
    req.pipe(takeUntil(this.destroyed)).subscribe({
      next: observations => {
        this.rows.set(this.toAlerts(observations));
        this.updatedAt = new Date();
        this.error = '';
        this.loading = false;
        this.changed();
      },
      error: () => {
        this.error = "Could not refresh the queue. Showing the last available data.";
        this.loading = false;
        this.changed();
      }
    });
  }

  private toAlerts(observations: ViolationAlertDto[]): AlertView[] {
    return observations
      .filter(u => this.names.has(u.examSessionId))
      .sort((a, b) => rank[observationPriority(a)] - rank[observationPriority(b)]
        || Date.parse(a.timestamp) - Date.parse(b.timestamp))
      .map(u => ({
        id: u.id.toString(),
        sessionId: u.examSessionId,
        time: new Date(u.timestamp).toLocaleTimeString('en-GB'),
        type: this.label(u.violationType),
        studentName: this.names.get(u.examSessionId) || `Session #${u.examSessionId}`,
        conf: Math.round(u.confidence * 100),
        relativeSec: u.relativeTimestampSeconds,
        raw: u
      }));
  }
}
