import { Component, EventEmitter, Input, Output } from '@angular/core';
import { lanes, ReviewQueue } from './review-queue';

@Component({
  selector: 'app-review-navigator',
  template: `
    <nav aria-label="Review list">
      <div class="position">
        <strong>{{ labels[queue.lane] }}</strong>
        <span>{{ queue.index + 1 }} of {{ queue.items.length }} · {{ queue.saved.size }} saved</span>
      </div>
      <div class="steps">
        <button aria-label="Previous attempt" [disabled]="busy || !queue.index"
          (click)="navigate.emit(queue.index - 1)">←</button>
        <select aria-label="Choose an attempt" [disabled]="busy" #attempt
          (change)="navigate.emit(+attempt.value); attempt.value = '' + queue.index">
          @for (item of queue.items; track item.id) {
            <option [value]="$index" [selected]="$index === queue.index">
              {{ $index + 1 }}. {{ item.name }} · #{{ item.id }} {{ queue.saved.has(item.id) ? '✓' : '' }}
            </option>
          }
        </select>
        <button [disabled]="busy" (click)="navigate.emit(queue.index + 1)">
          {{ queue.reachedEnd ? 'End list' : 'Skip →' }}
        </button>
      </div>
      <progress aria-label="Attempts saved in this list" [max]="queue.items.length" [value]="queue.saved.size"></progress>
    </nav>
  `,
  styles: [`
    :host { display: block; position: sticky; top: 10px; z-index: 3; margin-bottom: 20px; }
    nav { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; justify-content: space-between;
      background: var(--ink); color: white; padding: 14px 18px 17px; border-radius: 12px; position: relative;
      overflow: hidden; box-shadow: 0 4px 14px #102b431a; }
    .position { display: grid; gap: 2px; }
    span { color: #bcd2e3; font-size: 13px; font-variant-numeric: tabular-nums; }
    .steps { display: flex; gap: 6px; min-width: 0; max-width: 100%; }
    button, select { border: 1px solid #507085; border-radius: 7px; background: #203f57; padding: 8px 12px; }
    select { min-width: 0; width: min(29vw, 310px); text-overflow: ellipsis; }
    button { flex: none; font-weight: 600; }
    button:hover:not(:disabled) { background: #30546e; }
    progress { position: absolute; bottom: 0; left: 0; width: 100%; height: 4px; border: 0; background: #355168; }
    progress::-webkit-progress-bar { background: #355168; }
    progress::-webkit-progress-value { background: #63deca; }
    progress::-moz-progress-bar { background: #63deca; }
    @media(max-width: 900px) {
      :host { top: 62px; }
      .steps { flex: 1 1 350px; }
      select { flex: 1; }
    }
    @media(max-width: 600px) {
      :host { position: static; }
      nav { padding: 12px; }
      button, select { padding-inline: 8px; }
    }
  `]
})
export class ReviewNavigator {
  @Input({required: true}) queue!: ReviewQueue;
  @Input() busy = false;
  @Output() navigate = new EventEmitter<number>();
  readonly labels = lanes;
}
