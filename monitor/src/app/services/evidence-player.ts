import { Subscription } from 'rxjs';
import { findEvidenceChunk } from './evidence-timeline';
import type { VideoChunkDto, ViolationService } from './violation.service';

export type EvidenceStream = 'camera' | 'screen' | 'desk';

// Owned by one page. Switching sources invalidates both the list and any signed URL refresh.
export class EvidencePlayer {
  chunks: VideoChunkDto[] = [];
  index = 1;
  stream: EvidenceStream = 'camera';
  url = '';
  error = '';
  loading = false;
  currentTime = 0;
  duration = 0;
  isPlaying = false;
  playbackRate = 1;

  private sessionId?: number;
  private listing?: Subscription;
  private renewal?: Subscription;
  private recoveryAttempted = false;
  private requestedTime?: number;
  private pendingSeek: number | null = null;
  private resume = true;

  constructor(
    private readonly api: Pick<ViolationService, 'getVideoChunks'>,
    private readonly element: () => HTMLVideoElement | undefined,
    private readonly changed: () => void,
  ) {}

  get hasVideo(): boolean {
    return !!this.url;
  }

  get captureTime(): number {
    if (this.requestedTime !== undefined) return this.requestedTime;
    const chunk = this.chunks.find(c => c.chunkIndex === this.index);
    return (chunk?.metadata?.startOffsetSeconds ?? 0) + (this.pendingSeek ?? this.currentTime);
  }

  clear(): void {
    this.listing?.unsubscribe();
    this.sessionId = undefined;
    this.requestedTime = undefined;
    this.loading = false;
    this.chunks = [];
    this.selectSource();
  }

  load(sessionId: number, stream: EvidenceStream, timestamp?: number): void {
    this.clear();
    this.sessionId = sessionId;
    this.requestedTime = timestamp;
    this.stream = stream;
    this.loading = true;
    this.listing = this.api.getVideoChunks(sessionId, stream).subscribe({
      next: chunks => {
        this.loading = false;
        this.applyListing(chunks);
        this.changed();
      },
      error: () => {
        this.loading = false;
        this.error = 'Не вдалося завантажити список записів.';
        this.changed();
      },
    });
  }

  refresh(): void {
    if (!this.sessionId || this.loading || (this.listing && !this.listing.closed)
        || (this.renewal && !this.renewal.closed)) return;
    this.listing = this.api.getVideoChunks(this.sessionId, this.stream).subscribe({
      next: chunks => {
        this.applyListing(chunks);
        this.changed();
      },
      error: () => { /* Keep the current recording until the next poll. */ },
    });
  }

  private applyListing(chunks: VideoChunkDto[]): void {
    this.chunks = chunks;
    if (!chunks.length) return;
    if (!this.hasVideo) this.selectSource(chunks[0]);
    if (this.requestedTime !== undefined && !this.seekToEvent(this.requestedTime)) {
      this.error = 'Відео для цього моменту відсутнє або його час невідомий.';
    }
  }

  private selectSource(chunk?: VideoChunkDto): void {
    this.renewal?.unsubscribe();
    this.index = chunk?.chunkIndex ?? 1;
    this.url = chunk?.url ?? '';
    this.currentTime = 0;
    this.duration = 0;
    this.isPlaying = false;
    this.pendingSeek = null;
    this.resume = true;
    this.recoveryAttempted = false;
    this.error = '';
  }

  selectChunk(index: number): void {
    const chunk = this.chunks.find(c => c.chunkIndex === index);
    if (!chunk) return;
    this.cancelPendingSeek();
    if (chunk.chunkIndex !== this.index || chunk.url !== this.url) this.selectSource(chunk);
  }

  seekToEvent(timestamp: number): boolean {
    // An observation may be selected before the first list or the next live clip arrives.
    this.pendingSeek = null;
    this.requestedTime = timestamp;
    if (this.loading) return true;
    const chunk = findEvidenceChunk(this.chunks, timestamp);
    if (!chunk) return false;
    this.requestedTime = undefined;
    this.error = '';
    if (chunk.chunkIndex !== this.index) this.selectSource(chunk);
    this.seekToSeconds(timestamp - chunk.metadata!.startOffsetSeconds!);
    return true;
  }

  onVideoError(): void {
    if (this.renewal && !this.renewal.closed) return;
    if (!this.sessionId || this.recoveryAttempted) {
      this.error = 'Не вдалося відтворити відео. Перевірте доступність запису та з’єднання.';
      this.changed();
      return;
    }
    this.listing?.unsubscribe();
    this.recoveryAttempted = true;
    const offset = this.pendingSeek ?? this.element()?.currentTime ?? this.currentTime;
    const resume = this.pendingSeek !== null || this.isPlaying;
    this.renewal = this.api.getVideoChunks(this.sessionId, this.stream).subscribe({
      next: chunks => {
        const renewed = chunks.find(c => c.chunkIndex === this.index);
        if (!renewed || renewed.url === this.url) {
          this.error = 'Відео недоступне або пошкоджене.';
        } else {
          this.chunks = chunks;
          this.url = renewed.url;
          // A user seek made during renewal takes precedence over the saved position.
          if (this.pendingSeek === null) {
            this.pendingSeek = offset;
            this.resume = resume;
          }
          this.duration = 0;
          this.error = '';
        }
        this.changed();
      },
      error: () => {
        this.error = 'Не вдалося поновити доступ до відео.';
        this.changed();
      },
    });
  }

  onMetadataLoaded(): void {
    const video = this.element();
    if (!video) return;
    this.duration = Number.isFinite(video.duration) ? video.duration : 0;
    video.playbackRate = this.playbackRate;
    if (this.pendingSeek !== null && this.duration > 0) {
      const seconds = this.pendingSeek;
      this.pendingSeek = null;
      this.seekToSeconds(seconds, this.resume);
      this.resume = true;
    }
  }

  onTimeUpdate(): void {
    this.currentTime = this.element()?.currentTime ?? 0;
  }

  togglePlay(): void {
    const video = this.element();
    if (!video) return;
    if (video.paused) void video.play().catch(() => {});
    else video.pause();
  }

  setSpeed(rate: number): void {
    this.playbackRate = rate;
    const video = this.element();
    if (video) video.playbackRate = rate;
  }

  private cancelPendingSeek(): void {
    if (this.requestedTime !== undefined) this.error = '';
    this.requestedTime = undefined;
    this.pendingSeek = null;
  }

  seekToSeconds(seconds: number, play = true): void {
    this.cancelPendingSeek();
    const video = this.element();
    if (!video || this.duration <= 0 || (this.renewal && !this.renewal.closed)) {
      this.resume = play;
      this.pendingSeek = seconds;
      return;
    }
    video.currentTime = Math.max(0, Math.min(seconds, this.duration));
    this.currentTime = video.currentTime;
    if (play) void video.play().catch(() => {});
    else video.pause();
  }

  onTimelineClick(event: MouseEvent): void {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    if (rect.width <= 0 || this.duration <= 0) return;
    this.seekToSeconds((event.clientX - rect.left) / rect.width * this.duration);
  }
}
