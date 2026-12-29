import { ChangeDetectorRef, Component, ElementRef, EventEmitter, Output, ViewChild, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Subject } from 'rxjs';
import { Confirmation } from '../../../confirmation';
import { ObservationForm } from '../../../review/observation-form';
import { ObservationReview } from '../../../review/observation-review';
import { stamp } from '../../../services/evidence-timeline';
import { confidenceLabel, decisionLabel, deviceContext, episodeLabel, getViolationLabel } from '../../../services/observation-presentation';
import { ViolationAlertDto, ViolationService } from '../../../services/violation.service';

@Component({
  selector: 'app-event-decision',
  imports: [ObservationForm, RouterLink, Confirmation],
  template: `
    <dialog #dialog aria-labelledby="event-title" (keydown.escape)="cancel($event)" (cancel)="cancel($event)">
      @if (target; as event) {
        <header>
          <div>
            <h3 id="event-title">{{ name }} · Attempt #{{ event.examSessionId }}</h3>
            <p>Observation #{{ event.id }} · {{ stamp(event.relativeTimestampSeconds) }} · {{ label(event.violationType) }}</p>
          </div>
          <button class="secondary" (click)="cancel()" [disabled]="review.busy">Close</button>
        </header>
        <div class="context">
          <strong>{{ decision(event.reviewDecision) }}</strong>
          @if (event.reviewNotes) {
            <details [open]="refreshed">
              <summary>Last saved reason</summary>
              <p>{{ event.reviewNotes }}</p>
            </details>
          }
          <p>{{ device(event.violationType) || confidence(event) }} {{ episode(event) }}</p>
          @if (event.violationType === 'voice_activity') {
            <p>The recording does not identify the speaker. Listen before deciding.</p>
          }
          <p>Check the exam rules and the recording before and after this moment.</p>
          <p>Saving reopens the attempt for review unless access was permanently closed. It does not change marks.</p>
          <a [routerLink]="['/violation', event.id]" target="_blank" rel="noopener">Full evidence and decision history ↗</a>
        </div>
        @if (review.error) {
          <p role="alert">{{ review.error }}
            <button class="secondary" [disabled]="review.busy" (click)="refresh()">Refresh and keep notes</button>
          </p>
        }
        <app-observation-form [review]="review" [target]="event"
          hint="Save and next opens the next new event for this student."
          (submitDecision)="save($event)" />
      }
    </dialog>
    <app-confirmation />
  `,
  styles: [`
    dialog { width: min(560px, 96vw); padding: 20px; color: var(--ink); border: 0;
      border-radius: 14px; max-height: 90dvh; overflow: auto; overflow-wrap: anywhere; }
    dialog::backdrop { background: #102b4399; }
    header { display: flex; justify-content: space-between; gap: 10px; align-items: start; }
    p { margin: 5px 0; }
    summary { cursor: pointer; font-weight: 600; }
    details p { max-height: 100px; overflow: auto; white-space: pre-wrap; }
    .context { background: var(--paper); border-radius: 8px; padding: 12px; font-size: 13px; margin: 12px 0; }
  `]
})
export class EventDecision {
  @ViewChild('dialog') dialog!: ElementRef<HTMLDialogElement>;
  @ViewChild(Confirmation) confirmation!: Confirmation;
  @Output() saved = new EventEmitter<{event: ViolationAlertDto; advance: boolean}>();
  readonly stamp = stamp;
  readonly label = getViolationLabel;
  readonly device = deviceContext;
  readonly confidence = confidenceLabel;
  readonly decision = decisionLabel;
  readonly episode = episodeLabel;

  private readonly destroy = new Subject<void>();
  private readonly cdr = inject(ChangeDetectorRef);
  readonly review = new ObservationReview(inject(ViolationService), this.destroy, () => this.cdr.markForCheck());
  target?: ViolationAlertDto;
  name = '';
  refreshed = false;

  open(row: ViolationAlertDto, name: string) {
    // Polls can replace the roster. Keep the exact version the teacher reviewed.
    if (this.target) return;
    this.target = {...row};
    this.name = name;
    this.refreshed = false;
    this.review.select(null, this.target);
    this.cdr.detectChanges();
    this.dialog.nativeElement.showModal();
    if (!row.reviewVersion || this.review.requiresRefresh(row)) this.refresh();
  }

  refresh() {
    if (!this.target) return;
    this.review.reload(this.target, () => {
      this.refreshed = true;
      this.review.decision = '';
      if (this.review.success) this.close(true);
    });
  }

  save(advance: boolean) {
    if (!this.target || !this.review.decision) return;
    this.review.save(this.target, this.review.decision, () => this.close(true, advance));
  }

  cancel(event?: Event) {
    event?.preventDefault();
    if (!this.target || this.review.busy) return;
    if (this.review.success) return this.close(true);
    if (!this.review.decision && this.review.notes === (this.target.reviewNotes ?? '')) return this.close(false);
    this.confirmation.ask({
      title: 'Discard this decision?',
      message: 'The verdict and unsaved notes for observation #' + this.target.id + ' will be lost.',
      action: 'Discard changes', destructive: true
    }, () => this.close(false));
  }

  private close(saved: boolean, advance = false) {
    const event = this.target;
    this.dialog.nativeElement.close();
    this.target = undefined;
    if (event && saved) this.saved.emit({event, advance});
  }

  ngOnDestroy() {
    this.destroy.next();
    this.destroy.complete();
  }
}
