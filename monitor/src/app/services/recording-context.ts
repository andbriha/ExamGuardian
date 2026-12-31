import { ChangeDetectorRef, Component, ElementRef, EventEmitter, Input, OnChanges, OnDestroy, Output, SimpleChanges, ViewChild, inject } from '@angular/core';
import { DecimalPipe, NgTemplateOutlet } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Subscription, forkJoin, of } from 'rxjs';
import { catchError } from 'rxjs/operators';
import { environment } from '../../environments/environment';
import { VideoChunkDto, ViolationService, ViolationAlertDto } from './violation.service';
import { captureRange, findEvidenceChunk, stamp } from './evidence-timeline';
import { activityLabels, matchPaperActivity, PaperChange, PaperContext, QuestionSample } from './paper-activity';
import { EvidencePlayer } from './evidence-player';

import { AttemptTimeline } from '../review/attempt-timeline';
import { PairedMotion } from '../review/paired-motion';
import { momentAt, recordingReasons, TrackView, visitMoments, Moment } from '../review/attempt-tracks';
import { QuestionReview } from '../review/question-review';
import { Action, QuestionHistory } from '../review/question-history';
import { getViolationLabel } from './observation-presentation';

interface Sample extends QuestionSample {
  aspect: number;
  promptTop: number;
  promptBottom: number;
  scroll: number;
  calibration: number;
  x?: number;
  y?: number;
  error?: number;
}

type View = 'screen' | 'gaze' | 'desk' | 'camera';

@Component({
  standalone: true,
  selector: 'app-recording-context',
  imports: [DecimalPipe, NgTemplateOutlet, AttemptTimeline, QuestionReview],
  templateUrl: './recording-context.html',
  styleUrl: './recording-context.css',
})
export class RecordingContext implements OnChanges, OnDestroy {
  @Input({required:true}) player!: EvidencePlayer;
  @Input() sessionId?: number;
  @Input() camera = true;
  @Input() analyzeDesk = true;
  @Input() screen = true;
  get mediaEnabled() { return this.camera || this.screen; }
  @Input() gaze = false;
  @Input() desk = false;
  @Input() preferredView?: 'camera' | 'desk';
  @Input() observation?: string;
  @Input() observations: ViolationAlertDto[] = [];
  @Input() duration = 0;
  @Input() logging = false;
  @Input() expired = false;
  @Input() marker?: ViolationAlertDto | null;
  @Output() review = new EventEmitter<ViolationAlertDto>();
  @Output() navigated = new EventEmitter<void>();
  @ViewChild('face') face?: ElementRef<HTMLVideoElement>;
  @ViewChild(QuestionReview) journal?: QuestionReview;
  @ViewChild(QuestionReview, { read: ElementRef }) private journalHost?: ElementRef<HTMLElement>;

  @Output() answerReviewed = new EventEmitter<void>();

  get questionAtCursor() {
    const number = this.currentQuestion;
    return number == null ? undefined : this.questions.find(q => q.number === number);
  }

  showJournal(late = false, question?: QuestionHistory) {
    this.journal?.reveal(late);
    if (question) this.journal?.inspect(question);
    const host = this.journalHost?.nativeElement;
    host?.querySelector('button')?.focus({ preventScroll: true });
    host?.scrollIntoView({ block: 'start' });
  }
  readonly Math = Math;
  readonly stamp = stamp;
  readonly observationLabel = getViolationLabel;
  deskClips: VideoChunkDto[] = [];
  screenClips: VideoChunkDto[] = [];
  questions: QuestionHistory[] = [];
  private visits: Moment[] = [];
  companionPlaying = false;
  listError = '';
  private mediaRequest?: Subscription;
  deskObjects: {start: number; end: number; label: string}[] = [];
  paperChanges: PaperContext[] = [];
  private motionInputs?: { face: VideoChunkDto[]; desk: VideoChunkDto[]; model: PairedMotion };
  get pairedMotion() {
    const face = this.player.chunks, desk = this.deskClips;
    if (!this.motionInputs || this.motionInputs.face !== face || this.motionInputs.desk !== desk)
      this.motionInputs = { face, desk, model: new PairedMotion(face, desk) };
    return this.motionInputs.model;
  }
  paperLimit = 30;
  paperComparisons = 0;
  visiblePageSamples = 0;
  reviewedDeskSamples = 0;
  missingPaperClips = 0;
  incompleteDeskReview = false;
  @Input() live = false;
  @ViewChild('companion') companion?: ElementRef<HTMLVideoElement>;
  private readonly api = inject(ViolationService);
  private readonly http = inject(HttpClient);
  private readonly changes = inject(ChangeDetectorRef);
  private request?: Subscription;
  private poll?: ReturnType<typeof setInterval>;
  private chunks: VideoChunkDto[] = [];
  events: Sample[] = [];
  private deskActivity: QuestionSample[] = [];
  private samples: Sample[] = [];
  private positions: Sample[] = [];
  private clip?: VideoChunkDto;
  private retry = false;
  view: View = 'camera';
  overlay = true;
  heat = false;
  density: number[] = [];
  availability?: number;
  meanError?: number;
  calibrations = 0;
  selectedQuestion = 0;
  segmentOnly = false;
  private segmentIndex = 0;
  private activityLimit = 40;
  loading = false;
  failed = false;
  url = '';
  ratio = 16/9;
  readonly labels = activityLabels;

  private initialView(): View {
    if (!this.camera) return 'camera';
    if (!this.observation && this.preferredView === 'camera') return 'camera';
    if (this.observation === 'cell_phone') return this.desk ? 'desk' : 'camera';
    if (this.observation && ['face_missing', 'identity_uncertain', 'multiple_faces', 'extra_person',
        'earphone_detected', 'micro_earpiece'].includes(this.observation)) return 'camera';
    if (this.desk && (!this.observation || ['looking_down', 'book', 'laptop'].includes(this.observation)))
      return 'desk';
    return this.screen ? 'screen' : this.gaze ? 'gaze' : this.desk ? 'desk' : 'camera';
  }

  private summarizeDesk(clips: VideoChunkDto[]) {
    const changes: PaperChange[] = [];
    this.deskObjects = [];
    this.paperComparisons = this.missingPaperClips = 0;
    this.visiblePageSamples = this.reviewedDeskSamples = 0;
    this.incompleteDeskReview = !clips.length;
    for (const clip of clips) {
      const review = clip.cameraReview;
      const offset = captureRange(clip)?.start;
      if (!review || offset == null || review.status === 'pending' || review.status === 'unavailable') {
        this.incompleteDeskReview = true;
        continue;
      }
      if (review.paper) {
        if (review.samples != null && review.paper.visibleSamples != null) {
          this.reviewedDeskSamples += review.samples;
          this.visiblePageSamples += review.paper.visibleSamples;
        }
        this.paperComparisons += review.paper.comparisons;
        for (const change of review.paper.changes) {
          changes.push({before: offset + change.before, after: offset + change.after});
        }
      } else {
        this.missingPaperClips++;
      }
      for (const event of review.intervals) {
        if (event.reason === 'cell_phone' || event.reason === 'edge_candidate')
          this.deskObjects.push({start: offset + event.start, end: offset + event.end, label: recordingReasons[event.reason]});
      }
    }
    this.paperChanges = matchPaperActivity(changes, this.logging && !this.gaze ? this.deskActivity : this.samples);
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes['sessionId'] || changes['expired']) {
      this.motionInputs = undefined;
      this.companion?.nativeElement.pause();
      this.questions = [];
      this.deskActivity = [];
      this.visits = [];
      this.deskClips = this.screenClips = [];
      this.samples = this.positions = [];
      this.summarize();
    }
    const sourcesChanged = changes['camera'] || changes['sessionId'] || changes['screen'] || changes['desk'] ||
      changes['gaze'] || changes['expired'] || changes['logging'];
    if (sourcesChanged || changes['live']) {
      clearInterval(this.poll);
      this.mediaRequest?.unsubscribe();
      this.request?.unsubscribe();
      this.loading = false;
      this.listError = '';
      if (this.sessionId && this.camera && !this.expired) {
        this.loadMedia();
        if (this.live) this.poll = setInterval(() => {
          if (this.mediaRequest?.closed) this.loadMedia();
          if (!this.loading) this.loadSamples();
        }, 30000);
      }
    }
    if (sourcesChanged || (changes['observation'] && this.observation)) this.select(this.initialView());
    else {
      if (changes['live']) this.loadSamples();
      this.sync();
    }
  }

  ngOnDestroy() {
    this.request?.unsubscribe();
    this.mediaRequest?.unsubscribe();
    clearInterval(this.poll);
  }

  private loadMedia() {
    const id = this.sessionId;
    if (!id || !this.camera || this.expired) return;
    const clips = (view: 'desk' | 'screen', enabled: boolean) => enabled
      ? this.api.getVideoChunks(id, view).pipe(catchError(() => of(null))) : of([]);
    this.mediaRequest = forkJoin({desk: clips('desk', this.desk), screen: clips('screen', this.screen)})
      .subscribe(({desk, screen}) => {
        this.listError = desk == null || screen == null ? 'Some recording lists could not be refreshed.' : '';
        if (desk) this.deskClips = desk;
        if (screen) this.screenClips = screen;
        this.updateView();
        this.changes.markForCheck();
      });
  }

  refresh() {
    this.player.refresh();
    this.journal?.refresh();
    if (!this.mediaRequest || this.mediaRequest.closed) this.loadMedia();
    if (!this.loading) this.loadSamples();
  }

  select(view: View) {
    this.request?.unsubscribe();
    this.companion?.nativeElement.pause();
    this.companionPlaying = false;
    this.selectedQuestion = 0;
    this.segmentOnly = false;
    this.activityLimit = 40;
    this.view = view;
    this.url = '';
    this.clip = undefined;
    this.paperLimit = 30;
    this.failed = this.retry = this.heat = false;
    this.loading = false;
    this.updateView();
    this.loadSamples();
  }

  private updateView() {
    this.chunks = this.view === 'desk' ? this.deskClips : this.view === 'screen' ? this.screenClips : [];
    if (this.view === 'desk') this.summarizeDesk(this.chunks);
    this.sync();
  }

  private loadSamples() {
    const id = this.sessionId;
    const needsDeskActivity = this.view === 'desk' && !this.logging;
    if (!id || this.expired || this.view === 'camera' || (!this.gaze && !needsDeskActivity)) return;
    this.loading = true;
    this.request = this.http.get<Sample[]>(`${environment.apiUrl}/video/${id}/timeline`)
      .pipe(catchError(() => of([] as Sample[]))).subscribe(data => {
        this.loading = false;
        this.samples = data;
        if (this.view === 'desk') this.summarizeDesk(this.chunks);
        this.positions = data.filter(s => s.state !== 'activity');
        this.summarize();
        this.changes.markForCheck();
      });
  }

  setHistory(history: { questions: QuestionHistory[]; events: Action[] }) {
    this.questions = history.questions;
    this.visits = visitMoments(history.questions);
    if (this.logging && this.desk && !this.gaze) {
      // In a paper exam without gaze, the journal already contains every activity row.
      this.deskActivity = history.events.map(event => ({...event, state: 'activity'}));
      if (this.view === 'desk') this.summarizeDesk(this.chunks);
    }
  }

  get time() { return this.player.attemptTime; }
  get currentQuestion() { return this.time == null ? undefined : momentAt(this.visits, this.time)?.question; }
  get availableView(): 'desk' | 'screen' | undefined {
    const time = this.time;
    if (time == null || !this.player.inGap || (this.url && !this.failed)) return;
    if (this.view !== 'desk' && findEvidenceChunk(this.deskClips, time)) return 'desk';
    if (this.view !== 'screen' && findEvidenceChunk(this.screenClips, time)) return 'screen';
    return undefined;
  }

  get nextRecording() {
    const time = this.time;
    if (time == null || !this.player.inGap || (this.url && !this.failed)) return;
    let first: number | undefined;
    for (const clips of [this.player.chunks, this.deskClips, this.screenClips]) {
      for (const clip of clips) {
        const start = captureRange(clip)?.start;
        if (start != null && start > time && (first == null || start < first)) first = start;
      }
    }
    return first;
  }

  get playing() { return this.player.inGap ? this.companionPlaying : this.player.isPlaying; }

  seek(target: {time: number; play: boolean; view?: TrackView; keepObservation?: boolean}) {
    if (!this.mediaEnabled) return;
    if (!target.keepObservation) this.navigated.emit();
    if (!target.view && !findEvidenceChunk(this.player.chunks, target.time)
        && !findEvidenceChunk(this.chunks, target.time)) {
      if (findEvidenceChunk(this.deskClips, target.time)) this.select('desk');
      else if (findEvidenceChunk(this.screenClips, target.time)) this.select('screen');
    }
    if (this.camera && target.view && target.view !== 'camera' && target.view !== this.view) this.select(target.view);
    this.jump(target, target.play);
  }

  toggle() {
    if (!this.player.inGap) this.player.togglePlay();
    else {
      this.companionPlaying = !this.companionPlaying;
      this.player.followCompanion(this.time!, this.companionPlaying);
      this.sync();
    }
  }

  // Use absolute capture offsets, including when the two devices rotate at different times.
  sync() {
    if (this.segmentOnly && this.segmentIndex !== this.player.index) this.summarize();
    const time = this.time;
    const next = this.expired || time == null ? undefined : findEvidenceChunk(this.chunks, time);
    if (!this.player.inGap || !next) this.companionPlaying = false;
    if (next?.chunkIndex !== this.clip?.chunkIndex || (this.retry && next?.url !== this.url)) {
      this.clip = next;
      this.url = next?.url ?? '';
      this.failed = false;
      return;
    }
    const video = this.companion?.nativeElement;
    if (!video || !next || time == null || video.readyState < 1 ||
        video.currentSrc !== new URL(this.url, document.baseURI).href) return;
    const local = time - next.metadata!.startOffsetSeconds!;
    if (Math.abs(video.currentTime - local) > (this.playing ? .18 : .01)) video.currentTime = local;
    video.playbackRate = this.player.playbackRate;
    if (!this.playing) video.pause();
    else if (video.paused) void video.play().catch(() => {});
  }

  faceEnded() {
    this.player.advance();
    this.companionPlaying = this.player.inGap && !!findEvidenceChunk(this.chunks, this.time!);
    if (this.companionPlaying) this.player.followCompanion(this.time!, true);
    this.sync();
  }

  companionTick(video: HTMLVideoElement) {
    if (!this.player.inGap || !this.companionPlaying || !this.clip || video.seeking ||
        video.currentSrc !== new URL(this.url, document.baseURI).href) return;
    const range = captureRange(this.clip);
    if (!range) return;
    const offset = video.ended ? range.duration : Math.min(video.currentTime, range.duration);
    this.player.followCompanion(range.start + offset, true);
    this.sync();
  }

  metadata(video: HTMLVideoElement) {
    this.ratio = video.videoWidth / video.videoHeight || 16/9;
    this.retry = false;
    this.sync();
  }

  renew() {
    this.failed = true;
    if (!this.retry && (!this.mediaRequest || this.mediaRequest.closed)) {
      this.retry = true;
      this.loadMedia();
    }
  }

  private at(rows: Sample[]) {
    const t = this.time;
    if (t == null) return;
    let lo = 0, hi = rows.length;
    while (lo < hi) {
      const mid = (lo+hi) >>> 1;
      if (rows[mid].time <= t) lo = mid+1;
      else hi = mid;
    }
    const row = rows[lo-1];
    return row && t-row.time < 1.55 ? row : undefined;
  }

  get context() { return this.at(this.samples); }
  get position() {
    const row = this.at(this.positions);
    return row?.question === this.context?.question ? row : undefined;
  }
  get point() {
    const p = this.position;
    return p?.state === 'tracked' && this.inside(p) ? p : undefined;
  }
  private inside(p: Sample) { return p.x! >= 0 && p.x! <= 1 && p.y! >= 0 && p.y! <= 1; }
  get direction() {
    const p = this.position;
    if (p?.state === 'drift') return 'Alignment changed';
    if (p?.state !== 'tracked') return 'Tracking unavailable';
    const margin = Math.min(p.x!,1-p.x!,p.y!,1-p.y!);
    if (Math.abs(margin) <= p.error!) return 'Near screen edge · uncertain';
    if (p.x! < 0) return 'Left of screen';
    if (p.x! > 1) return 'Right of screen';
    if (p.y! < 0) return 'Above screen';
    if (p.y! > 1) return 'Below screen';
    return 'On screen';
  }

  get shownEvents() { return this.events.slice(0,this.activityLimit); }
  showMore() { this.activityLimit += 40; }

  jump(row: {time: number}, play = true) {
    if (!this.mediaEnabled) return;
    const covered = this.player.seekToEvent(row.time, play);
    this.companionPlaying = !covered && play;
    this.sync();
  }

  summarize() {
    this.events = this.samples.filter(row => row.state === 'activity' && row.activity !== 'scroll' && row.activity !== 'context');
    this.segmentIndex = this.player.index;
    const meta = this.player.chunks.find(c => c.chunkIndex === this.segmentIndex)?.metadata;
    const start = meta?.startOffsetSeconds ?? 0;
    const end = start + (meta?.durationSeconds ?? 0);
    const rows = this.positions.filter(p => (!this.selectedQuestion || p.question === this.selectedQuestion)
        && (!this.segmentOnly || (p.time >= start && p.time < end)));
    const tracked = rows.filter(p => p.state === 'tracked');
    this.calibrations = rows.reduce((n,p) => Math.max(n,p.calibration),0);
    this.availability = rows.length ? 100*tracked.length/rows.length : undefined;
    this.meanError = tracked.length ? 100*tracked.reduce((sum,p) => sum+p.error!,0)/tracked.length : undefined;
    const bins = Array<number>(144).fill(0);
    for (const p of tracked) if (this.inside(p)) bins[Math.min(8,Math.floor(9*p.y!))*16+Math.min(15,Math.floor(16*p.x!))]++;
    const peak = Math.max(1,...bins);
    this.density = bins.map(count => Math.sqrt(count/peak));
  }
}
