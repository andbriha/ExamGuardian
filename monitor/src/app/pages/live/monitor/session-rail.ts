import { Component, EventEmitter, Input, Output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { AlertQueue, AlertView } from './alert-queue';
import { section, nextStep, sessionFilters, StudentSessionView } from './live-roster';
import { stamp } from '../../../services/evidence-timeline';
import { priorityLabel, deviceContext } from '../../../services/observation-presentation';

@Component({
  selector: 'app-session-rail',
  imports: [FormsModule, DatePipe],
  templateUrl: './session-rail.html',
  styleUrl: './session-rail.css'
})
export class SessionRail {
  @Input({required: true}) queue!: AlertQueue;
  @Input({required: true}) sessions!: StudentSessionView[];
  @Input() eventId?: number;
  @Input() selected?: number;
  @Input() showQueue = false;
  @Input() search = '';
  @Input() requests = 0;
  @Output() seeRequests = new EventEmitter<void>();
  @Input() filtered = false;
  @Output() showQueueChange = new EventEmitter<boolean>();
  @Output() searchChange = new EventEmitter<string>();
  @Output() pick = new EventEmitter<StudentSessionView>();
  @Output() jump = new EventEmitter<AlertView>();
  @Output() reset = new EventEmitter<void>();

  readonly section = section;
  readonly nextStep = nextStep;
  readonly filters = sessionFilters;
  readonly priority = priorityLabel;
  readonly device = deviceContext;
  readonly stamp = stamp;
}
