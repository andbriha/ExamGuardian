import type { VideoChunkDto } from './violation.service';

function captureRange(chunk: VideoChunkDto) {
  const start = chunk.metadata?.startOffsetSeconds;
  const duration = chunk.metadata?.durationSeconds;
  if (typeof start !== 'number' || !Number.isFinite(start) || start < 0 ||
      typeof duration !== 'number' || !Number.isFinite(duration) || duration <= 0) {
    return undefined;
  }
  return { start, duration };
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

export function timelineMarkers<T extends { relativeTimestampSeconds: number }>(
  observations: readonly T[],
  chunk: VideoChunkDto | undefined,
  playbackDuration: number,
) {
  const range = chunk && captureRange(chunk);
  if (!range) return [];
  const duration = Number.isFinite(playbackDuration) && playbackDuration > 0
    ? playbackDuration : range.duration;

  return observations
    .filter(event => contains(range, event.relativeTimestampSeconds))
    .map(event => {
      const offset = event.relativeTimestampSeconds - range.start;
      return { event, offset, percent: Math.min(100, offset / duration * 100) };
    });
}
