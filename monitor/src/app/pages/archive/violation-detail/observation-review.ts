import { Observable, takeUntil } from 'rxjs';
import { ViolationAlertDto, ViolationService } from '../../../services/violation.service';

const refreshError = 'Не вдалося оновити спостереження.';

type ReviewApi = Pick<ViolationService, 'markAsReviewed' | 'getById'>;
export type Decision = Parameters<ReviewApi['markAsReviewed']>[1];

export function nextObservation(rows: ViolationAlertDto[], target: ViolationAlertDto) {
  return rows.find(row => row.examSessionId === target.examSessionId && row.id !== target.id
    && (row.reviewDecision === 'Pending' || row.reviewDecision === 'LegacyReviewed'));
}

export class ObservationReview {
  private readonly drafts = new Map<number, string>();
  private readonly needsRefresh = new Set<number>();
  notes = '';
  decision: Decision | '' = '';
  error = '';
  success = '';
  busy = false;

  constructor(
    private api: ReviewApi,
    private destroyed: Observable<void>,
    private changed: () => void,
  ) {}

  select(previous: ViolationAlertDto | null, target: ViolationAlertDto): void {
    if (previous) this.drafts.set(previous.id, this.notes);
    this.notes = this.drafts.get(target.id) ?? target.reviewNotes ?? '';
    this.decision = '';
    this.success = '';
    this.error = this.requiresRefresh(target) ? refreshError : '';
  }

  requiresRefresh(target: ViolationAlertDto | null): boolean {
    return !!target && this.needsRefresh.has(target.id);
  }

  save(target: ViolationAlertDto, decision: Decision, saved: () => void): void {
    if (this.busy || this.requiresRefresh(target)) return;
    if (!target.reviewVersion) {
      this.needsRefresh.add(target.id);
      this.error = refreshError;
      return;
    }
    this.success = '';
    const notes = this.notes;
    if (!notes.trim()) {
      this.error = 'Поясніть рішення після перегляду контексту.';
      return;
    }

    this.busy = true;
    this.error = '';
    this.api.markAsReviewed(target.id, decision, notes, target.reviewVersion)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: () => {
          target.reviewDecision = decision;
          target.reviewNotes = notes;
          target.isReviewed = true;
          this.decision = '';
          this.success = `Рішення для спостереження #${target.id} збережено.`;
          // PATCH returns 204. A second decision needs the version from the GET.
          this.needsRefresh.add(target.id);
          this.fetch(target, saved);
        },
        error: error => {
          this.busy = false;
          if (error.status === 409 || error.status === 428) this.needsRefresh.add(target.id);
          this.error = error.error?.message || 'Рішення не збережено. Перевірте з’єднання та спробуйте повторно.';
          this.changed();
        }
      });
  }

  reload(target: ViolationAlertDto, refreshed: () => void): void {
    if (this.busy) return;
    this.busy = true;
    this.fetch(target, refreshed);
  }

  private fetch(target: ViolationAlertDto, refreshed: () => void): void {
    this.api.getById(target.id).pipe(takeUntil(this.destroyed)).subscribe({
      next: fresh => {
        this.busy = false;
        if (!fresh.reviewVersion) {
          this.needsRefresh.add(target.id);
          this.error = refreshError;
          this.changed();
          return;
        }
        this.needsRefresh.delete(target.id);
        this.error = '';
        Object.assign(target, fresh);
        refreshed();
        this.changed();
      },
      error: () => {
        this.busy = false;
        this.error = refreshError;
        this.changed();
      }
    });
  }
}
