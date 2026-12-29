import { Component, EventEmitter, Input, Output } from '@angular/core';
import { NgIf } from '@angular/common';
import { FormsModule } from '@angular/forms';
import type { ObservationReview } from './observation-review';
import type { ViolationAlertDto } from '../services/violation.service';

@Component({
  selector: 'app-observation-form',
  imports: [FormsModule, NgIf],
  templateUrl: './observation-form.html',
  styleUrl: './observation-form.css'
})
export class ObservationForm {
  @Input({ required: true }) review!: ObservationReview;
  @Input({ required: true }) target!: ViolationAlertDto;
  @Input() hint = 'Drafts stay on this page until you leave.';
  @Output() submitDecision = new EventEmitter<boolean>();

  get cannotSave() {
    return this.review.busy || this.review.requiresRefresh(this.target) ||
      !this.review.decision || !this.review.notes.trim();
  }
}
