import { Observable, Subscription, takeUntil } from 'rxjs';
import { SessionService } from '../../../services/session.service';

type DecisionsApi = Pick<SessionService, 'appeal' | 'decideAppeal' | 'terminate'>;

export class AttemptDecisions {
  appeal?: { id: number; reason: string; photo?: string; at: string };
  saving = false;
  error = '';
  private lookup?: Subscription;
  private selectedId?: number;

  constructor(
    private api: DecisionsApi,
    private destroyed: Observable<void>,
    private changed: () => void,
    private reload: () => void,
  ) {}

  select(id?: number): void {
    this.lookup?.unsubscribe();
    this.selectedId = id;
    this.appeal = undefined;
    this.error = '';
  }

  showAppeal(id: number): void {
    if (this.saving || id !== this.selectedId) return;
    this.select(id);
    this.lookup = this.api.appeal(id).pipe(takeUntil(this.destroyed)).subscribe({
      next: data => {
        this.appeal = { id, ...data };
        this.changed();
      },
      error: () => {
        this.error = 'Cannot load request.';
        this.changed();
      }
    });
  }

  decide(id: number, allow: boolean, notes: string): void {
    if (this.saving || this.appeal?.id !== id || !notes.trim()) return;
    const request = this.api.decideAppeal(id, allow, notes.trim(), this.appeal.at);
    this.save(id, request, 'Decision not saved. Refresh the request.');
  }

  terminate(id: number): void {
    if (this.saving || id !== this.selectedId) return;
    this.save(id, this.api.terminate(id), 'Не вдалося припинити спробу.');
  }

  private save(id: number, request: Observable<unknown>, failure: string): void {
    this.saving = true;
    this.error = '';
    request.pipe(takeUntil(this.destroyed)).subscribe({
      next: () => {
        this.saving = false;
        if (this.selectedId === id) this.select(id);
        this.reload();
        this.changed();
      },
      error: () => {
        this.saving = false;
        if (this.selectedId === id) this.error = failure;
        this.changed();
      }
    });
  }
}
