import type { VideoChunkDto } from './violation.service';

export function captureRange(chunk: VideoChunkDto) {
  const start = chunk.metadata?.startOffsetSeconds;
  const duration = chunk.metadata?.durationSeconds;
  if (typeof start !== 'number' || !Number.isFinite(start) || start < 0 ||
      typeof duration !== 'number' || !Number.isFinite(duration) || duration <= 0) {
    return undefined;
  }
  return { start, duration };
}

export function stamp(time: number): string {
  const seconds = Math.floor(time);
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
}

// Continue only across a real boundary. Never jump over missing footage.
export function followingClip(clips: VideoChunkDto[], current: VideoChunkDto) {
  const range = captureRange(current);
  if (!range) return;
  const end = range.start + range.duration;
  return clips.find(clip => {
    const next = captureRange(clip);
    return next && next.start > range.start && next.start <= end + .001 && next.start + next.duration > end + .001;
  });
}


export function attemptLength(start?: string, end?: string) {
  if (!start || !end) return 0;
  const seconds = (Date.parse(end) - Date.parse(start)) / 1000;
  return Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
}

function contains(range: { start: number; duration: number }, seconds: number): boolean {
  return seconds >= range.start && seconds < range.start + range.duration;
}

export function findEvidenceChunk(chunks: VideoChunkDto[], seconds: number): VideoChunkDto | undefined {
  return chunks.find(chunk => {
    const range = captureRange(chunk);
    return range && contains(range, seconds);
  });
}
