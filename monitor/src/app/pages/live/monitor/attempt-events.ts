import { Component, EventEmitter, Input, Output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { stamp } from '../../../services/evidence-timeline';
import { ViolationAlertDto } from '../../../services/violation.service';
import { confidenceLabel, decisionLabel, deviceContext, episodeLabel, getViolationDetail,
  getViolationLabel, priorityLabel } from '../../../services/observation-presentation';

@Component({
  selector: 'app-attempt-events',
  imports: [RouterLink],
  template: `
    <details #list>
      <summary>Observations · {{ events.length }} @if (pending) { · {{ pending }} open }</summary>
      <div class="rows">
        @for (v of events; track v.id) {
          <div class="row" [class.active]="v.id === selected?.id">
            <button class="secondary" (click)="seek.emit(v); list.open = false"
                    [attr.aria-label]="'Show ' + label(v.violationType) + ' at ' + stamp(v.relativeTimestampSeconds)">
              ▷ {{ stamp(v.relativeTimestampSeconds) }}
            </button>
            <div>
              <strong>{{ label(v.violationType) }}</strong>
              <p>{{ device(v.violationType) ? 'Device check' : priority(v) }} · {{ decision(v.reviewDecision) }}</p>
              <details>
                <summary>Details</summary>
                <p>{{ device(v.violationType) || confidence(v) }} {{ episode(v) }}</p>
                <p>{{ detail(v) }}</p>
              </details>
            </div>
            <a [routerLink]="['/violation', v.id]" target="_blank" rel="noopener" (click)="leaving.emit()">Review ↗</a>
          </div>
        }
      </div>
    </details>
    @if (selected; as v) {
      <div class="selection">
        <strong>{{ stamp(v.relativeTimestampSeconds) }} · {{ label(v.violationType) }}</strong>
        <span>{{ decision(v.reviewDecision) }}</span>
        <button class="action" [disabled]="unavailable" (click)="decide.emit(v)">Review event</button>
      </div>
    }
  `,
  styles: [`
    :host { display: block; font-size: 13px; margin-block: 8px; }
    summary { cursor: pointer; color: var(--accent); font-weight: 600; padding-block: 4px; }
    .rows { max-height: 280px; overflow: auto; }
    .row { display: grid; grid-template-columns: auto 1fr auto; align-items: start; }
    .selection { display: flex; flex-wrap: wrap; align-items: center; }
    .action { margin-left: auto; min-height: 32px; padding: 4px 10px; }
    .row, .selection { gap: 8px; padding: 10px; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
    p, span { color: var(--muted); }
    .selection, .active { background: var(--tint); border-radius: 8px; }
    a { margin-left: auto; font-weight: 600; }
    .secondary { min-height: 32px; padding: 5px 8px; font-variant-numeric: tabular-nums; }
    @media(max-width: 540px) { .row { grid-template-columns: 1fr; } }
  `]
})
export class AttemptEvents {
  @Input({ required: true }) events!: ViolationAlertDto[];
  @Input() selected: ViolationAlertDto | null = null;
  @Input() pending = 0;
  @Input() unavailable = false;
  @Output() decide = new EventEmitter<ViolationAlertDto>();
  @Output() seek = new EventEmitter<ViolationAlertDto>();
  @Output() leaving = new EventEmitter<void>();
  readonly stamp = stamp;
  readonly label = getViolationLabel;
  readonly device = deviceContext;
  readonly priority = priorityLabel;
  readonly decision = decisionLabel;
  readonly episode = episodeLabel;
  readonly confidence = confidenceLabel;
  readonly detail = getViolationDetail;
}
