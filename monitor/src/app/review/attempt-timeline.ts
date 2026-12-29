import { Directive, ElementRef, inject, Component, EventEmitter, Input, OnChanges, Output, SimpleChanges } from '@angular/core';
import { VideoChunkDto, ViolationAlertDto } from '../services/violation.service';
import { stamp } from '../services/evidence-timeline';
import { QuestionHistory } from './question-history';
import type { PairedMotion } from './paired-motion';
import { buildTracks, lastVisit, Moment, Track, TrackView } from './attempt-tracks';

// A long exam can have thousands of edits. Draw the static tracks once per
// data change. The playback cursor is independent of this layer.
@Directive({selector: 'canvas[trackRail]', standalone: true})
export class TrackRail implements OnChanges {
  @Input({required: true}) trackRail!: Track;
  @Input({required: true}) duration!: number;
  private readonly canvas = inject(ElementRef<HTMLCanvasElement>).nativeElement;

  ngOnChanges() {
    const ctx = this.canvas.getContext('2d');
    if (!ctx) return;
    const scale = this.canvas.width / this.duration;
    const accent = getComputedStyle(this.canvas).getPropertyValue('--accent').trim() || '#08766d';
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    for (const span of this.trackRail.spans) {
      const point = span.start === span.end;
      const x = span.start * scale;
      const width = Math.max(2, (span.end - span.start) * scale);
      ctx.fillStyle = span.kind === 'review' ? '#b54708' : span.kind === 'save' ? '#2365bb' : accent;
      if (span.kind === 'pending') {
        ctx.fillStyle = '#8fa5ba';
        for (let i = 0; i < width; i += 12) ctx.fillRect(x + i, 5, Math.min(6, width - i), 12);
      } else if (point) {
        ctx.fillRect(x - 6, 3, 12, 16);
      } else {
        ctx.fillRect(x, 5, width, 12);
        ctx.clearRect(x + width - 1, 5, 1, 12);
      }
    }
  }
}

@Component({
  standalone: true,
  selector: 'app-attempt-timeline',
  imports: [TrackRail],
  templateUrl: './attempt-timeline.html',
  styleUrl: './attempt-timeline.css',
})
export class AttemptTimeline implements OnChanges {
  @Input() camera: VideoChunkDto[] = [];
  @Input() screen?: VideoChunkDto[];
  @Input() desk?: VideoChunkDto[];
  @Input() pairedMotion?: PairedMotion;
  @Input() observations: ViolationAlertDto[] = [];
  @Input() questions: QuestionHistory[] = [];
  @Input() duration = 0;
  @Input() time?: number;
  @Input() logging = false;
  @Output() seek = new EventEmitter<{time: number; view?: TrackView; play: boolean; keepObservation?: boolean}>();
  @Output() review = new EventEmitter<ViolationAlertDto>();
  readonly stamp = stamp;
  model = buildTracks(this);
  preview?: string;
  limit = 20;

  replay() {
    this.seek.emit({time: Math.max(0, this.position - 3), play: true, keepObservation: true});
  }

  selectMoment(span: Moment) {
    if (span.observation) this.review.emit(span.observation);
    else this.seek.emit({time: span.start, view: span.view, play: false});
  }

  get position() { return Math.min(this.time ?? 0, this.model.duration); }
  get visit() { return this.time == null ? undefined : lastVisit(this.model.visits, this.time); }

  ngOnChanges(changes: SimpleChanges) {
    if (Object.keys(changes).some(key => key !== 'time')) {
      this.model = buildTracks(this);
      this.preview = undefined;
    }
  }

  at(event: MouseEvent, track: Track, select = false) {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    if (!rect.width) return;
    const scale = this.model.duration / rect.width;
    const time = Math.max(0, Math.min(this.model.duration, (event.clientX - rect.left) * scale));
    const span = this.nearest(track, time, scale);
    const target = span && (span.start === span.end || track.label === 'Review') ? span.start : time;
    const label = stamp(target) + ' · ' + (span?.label ?? 'No ' + track.label.toLowerCase() + ' data');
    if (!select) { this.preview = label; return; }
    this.preview = undefined;
    if (span?.observation) this.review.emit(span.observation);
    else this.seek.emit({time: target, view: span?.view ?? track.view, play: false});
  }

  private nearest(track: Track, time: number, scale: number) {
    let best: Moment | undefined;
    let distance = Infinity;
    for (const span of track.spans) {
      if (span.start > time + 5 * scale) break;
      const gap = Math.abs(time - span.start);
      if (span.end === span.start ? gap <= 5 * scale : time >= span.start && time < span.end) {
        if (gap < distance) { best = span; distance = gap; }
      }
    }
    return best;
  }

  scrub(value: number) {
    this.preview = undefined;
    this.seek.emit({time: value, play: false});
  }
}
