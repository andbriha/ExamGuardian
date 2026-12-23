import { Component, EventEmitter, Input, OnChanges, Output, inject, signal, DestroyRef } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { SessionService } from '../../../services/session.service';
import { StudentSessionView } from './live-roster';

@Component({
  selector: 'app-extension-decision',
  imports: [FormsModule, DatePipe],
  templateUrl: './extension-decision.html',
  styleUrl: './extension-decision.css'
})
export class ExtensionDecision implements OnChanges {
  @Input({required: true}) student!: StudentSessionView;
  @Input() unavailable = false;
  @Output() changed = new EventEmitter<void>();
  private service = inject(SessionService);
  private destroyRef = inject(DestroyRef);
  private sessionId?: number;
  extraMinutes = 5;
  reason = '';
  saving = signal(false);
  error = signal('');

  ngOnChanges() {
    if (this.sessionId === this.student.sessionId) return;
    this.sessionId = this.student.sessionId;
    this.reason = '';
    this.extraMinutes = this.student.measuredOutageSeconds
      ? Math.min(15, Math.max(1, Math.ceil(this.student.measuredOutageSeconds / 60)))
      : 5;
    this.error.set('');
  }

  decide(minutes: number) {
    const id = this.student.sessionId;
    const reason = this.reason.trim();
    if (this.saving() || this.unavailable || !reason || !Number.isInteger(minutes) || minutes < 0 || minutes > 15) return;
    this.saving.set(true);
    this.service.decideExtraTime(id, minutes, reason).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: () => {
        this.saving.set(false);
        if (id === this.sessionId) this.reason = '';
        this.changed.emit();
      },
      error: () => {
        this.saving.set(false);
        if (id === this.sessionId) this.error.set('Decision not confirmed. Check the status and deadline.');
        this.changed.emit();
      }
    });
  }
}
