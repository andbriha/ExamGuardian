import { Component, Input, OnChanges, OnDestroy, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';
import { ViolationAlertDto, ViolationService } from '../../../services/violation.service';
import { decisionLabel, getViolationLabel } from '../../../services/observation-presentation';
import { stamp } from '../../../services/evidence-timeline';

@Component({
  selector: 'app-review-events',
  imports: [RouterLink],
  template: `
    <section aria-label="Observations to check">
      <strong>Observations to check</strong>
      <p>Open the recording at the event, then refresh this attempt after saving a decision.</p>
      @if (failed()) {
        <p role="alert">Could not load events. <button class="secondary" (click)="load()">Retry</button></p>
      } @else if (events(); as rows) {
        <div class="events">
          @for (row of rows; track row.id) {
            <a [routerLink]="['/violation', row.id]" target="_blank" rel="noopener">
              <b>{{ stamp(row.relativeTimestampSeconds) }}</b>
              <span>{{ label(row.violationType) }}</span>
              <small>
                @if (row.blocksAcceptance === false) { Context only }
                @else if (row.blocksAcceptance && row.reviewDecision !== 'Confirmed') { Decision required }
                @else { {{ status(row.reviewDecision) }} }
                ↗
              </small>
            </a>
          } @empty {
            <p>No matching events remain. Refresh attempt status.</p>
          }
        </div>
      } @else { <p role="status">Loading events…</p> }
    </section>
  `,
  styles: [`
    section { background: #fff7e8; border-radius: 9px; padding: 14px 16px; }
    p, small { color: var(--muted); font-size: 13px; }
    .events { max-height: 190px; overflow: auto; }
    a { display: flex; gap: 8px 12px; flex-wrap: wrap; padding: 9px 0; margin-top: 6px;
      border-top: 1px solid #ebddbf; text-decoration: none; align-items: center; }
    a:hover span { text-decoration: underline; }
    b { color: var(--ink); font-variant-numeric: tabular-nums; }
    span { font-weight: 600; }
    small { margin-left: auto; }
  `]
})
export class ReviewEvents implements OnChanges, OnDestroy {
  @Input({required: true}) sessionId!: number;
  readonly events = signal<ViolationAlertDto[] | null>(null);
  readonly failed = signal(false);
  readonly stamp = stamp;
  readonly label = getViolationLabel;
  readonly status = decisionLabel;
  private readonly api = inject(ViolationService);
  private request?: Subscription;

  ngOnChanges() { this.load(); }
  ngOnDestroy() { this.request?.unsubscribe(); }

  load() {
    this.request?.unsubscribe();
    this.events.set(null);
    this.failed.set(false);
    this.request = this.api.getBySession(this.sessionId).subscribe({
      next: rows => this.events.set(rows.filter(row => row.examSessionId === this.sessionId &&
        ['Pending', 'LegacyReviewed', 'InsufficientEvidence', 'Confirmed'].includes(row.reviewDecision))
        .sort((a, b) => Number(!!b.blocksAcceptance) - Number(!!a.blocksAcceptance)
          || a.relativeTimestampSeconds - b.relativeTimestampSeconds)),
      error: () => this.failed.set(true)
    });
  }
}
