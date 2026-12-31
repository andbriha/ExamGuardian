import { Component, EventEmitter, Input, OnChanges, OnDestroy, SimpleChanges, Output, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Subscription } from 'rxjs';
import { environment } from '../../environments/environment';
import { activityLabels } from '../services/paper-activity';
import { stamp } from '../services/evidence-timeline';
import { Action, Journal, LateAnswer, QuestionHistory, questionHistory } from './question-history';

@Component({
  standalone: true,
  imports: [DatePipe],
  selector: 'app-question-review',
  templateUrl: './question-review.html',
  styleUrl: './question-review.css',
})
export class QuestionReview implements OnChanges, OnDestroy {
  @Input({ required: true }) sessionId!: number;
  @Input() finished = false;
  @Input() logging = false;
  @Input() playback = true;
  @Input() set playbackQuestion(number: number | undefined) {
    this.playing = number;
    if (number && this.follow && this.selected?.number !== number) {
      this.select(this.questions().find(q => q.number === number));
    }
  }
  playing?: number;
  follow = true;
  private poll?: ReturnType<typeof setInterval>;
  @Output() history = new EventEmitter<{questions: QuestionHistory[]; events: Action[]}>();
  @Output() reviewed = new EventEmitter<void>();
  @Output() seek = new EventEmitter<number>();
  private readonly http = inject(HttpClient);
  private request?: Subscription;
  private currentSession?: number;
  readonly loading = signal(false);
  readonly failed = signal(false);
  readonly questions = signal<QuestionHistory[]>([]);
  readonly labels = activityLabels;
  open = false;
  enabled = false;
  saved = 0;
  late = new Map<number, LateAnswer>();
  acknowledged: Partial<Record<number, boolean>> = {};

  secondsLate(change: LateAnswer): number {
    return Math.ceil((Date.parse(change.receivedAt) - Date.parse(change.deadlineUtc)) / 1000);
  }

  reasons: Partial<Record<number, string>> = {};
  pending = 0;
  readonly deciding = signal(false);
  readonly decisionError = signal('');
  private decision?: Subscription;

  decide(id: number, accept: boolean) {
    const reason = this.reasons[id]?.trim();
    const change = this.late.get(id);
    if (!change || !reason || this.deciding() || change.accepted != null) return;
    if (accept && !this.acknowledged[id]) return;
    this.deciding.set(true);
    this.decisionError.set('');
    this.decision = this.http.post(
      environment.apiUrl + '/video/' + this.sessionId + '/timeline/questions/' + id + '/decision',
      accept ? {accept, reason, acknowledgeUnverifiedTime: true} : {accept, reason}
    ).subscribe({
      next: () => {
        this.deciding.set(false);
        delete this.reasons[id];
        delete this.acknowledged[id];
        this.reviewed.emit();
        this.refresh();
      },
      error: () => {
        this.deciding.set(false);
        this.decisionError.set('Decision not confirmed. Refresh to check the current answer before retrying.');
      },
    });
  }
  selected?: QuestionHistory;
  limit = 12;
  actionLimit = 8;

  ngOnChanges(changes: SimpleChanges) {
    if (!changes["sessionId"] && !changes["finished"] && !changes["logging"]) return;
    if (this.currentSession !== this.sessionId) {
      this.currentSession = this.sessionId;
      this.decision?.unsubscribe();
      this.deciding.set(false);
      this.decisionError.set('');
      this.late.clear();
      this.reasons = {};
      this.acknowledged = {};
      this.pending = 0;
      this.focusPending = false;
      this.follow = true;
      this.request?.unsubscribe();
      this.questions.set([]);
      this.selected = undefined;
      this.enabled = false;
      this.saved = 0;
      this.failed.set(false);
      this.loading.set(false);
    }
    clearInterval(this.poll);
    if (this.logging || this.open) this.refresh();
    if (!this.finished && this.logging) {
      this.poll = setInterval(() => { if (!this.loading()) this.refresh(); }, 30000);
    }
  }

  ngOnDestroy() {
    this.decision?.unsubscribe();
    clearInterval(this.poll);
    this.request?.unsubscribe();
  }

  get hasDraft() {
    return Object.values(this.reasons).some(reason => !!reason?.trim());
  }

  private focusPending = false;

  reveal(late: boolean) {
    if (!this.open) this.toggle();
    this.focusPending = late;
    if (late && !this.loading()) this.selectPending();
  }

  private selectPending() {
    this.focusPending = false;
    const pending = this.questions().find(q => this.late.has(q.id) && this.late.get(q.id)?.accepted == null);
    if (pending) this.inspect(pending);
  }

  toggle() {
    this.open = !this.open;
    if (this.open) {
      if (!this.questions().length && !this.loading()) this.refresh();
    } else if (!this.logging) {
      this.request?.unsubscribe();
      this.loading.set(false);
    }
  }

  refresh() {
    this.request?.unsubscribe();
    this.loading.set(true);
    this.failed.set(false);
    const url = `${environment.apiUrl}/video/${this.sessionId}/timeline/questions`;
    this.request = this.http.get<Journal>(url).subscribe({
      next: data => {
        if (data.sessionId !== this.sessionId) { this.unavailable(); return; }
        const rows = questionHistory(data);
        this.enabled = data.enabled;
        this.late = new Map((data.lateAnswers ?? []).map(row => [row.questionId, row]));
        this.pending = (data.lateAnswers ?? []).filter(row => row.accepted == null).length;
        this.saved = rows.filter(q => q.saved).length;
        const match = rows.find(q => q.id === this.selected?.id);
        if (match) this.selected = match;
        else this.select(rows.find(q => q.number === this.playing) ?? rows[0]);
        this.questions.set(rows);
        if (this.focusPending) this.selectPending();
        this.history.emit({questions: rows, events: data.events});
        this.loading.set(false);
      },
      error: () => this.unavailable(),
    });
  }

  private unavailable() {
    this.loading.set(false);
    this.failed.set(true);
    this.history.emit({questions: [], events: []});
    this.questions.set([]);
    this.selected = undefined;
  }

  inspect(question: QuestionHistory) {
    this.follow = false;
    this.select(question);
  }

  followPlayback() {
    this.follow = true;
    this.playbackQuestion = this.playing;
  }

  select(question?: QuestionHistory) {
    this.selected = question;
    this.limit = 12;
    this.actionLimit = 8;
  }

  readonly stamp = stamp;
}
