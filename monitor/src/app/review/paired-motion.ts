import { captureRange } from '../services/evidence-timeline';
import type { PaperChange } from '../services/paper-activity';
import type { MotionTimes, VideoChunkDto } from '../services/violation.service';

type Sample = { at: number; flags: Set<keyof MotionTimes>; clip: VideoChunkDto };
export interface ContextGap { start: number; end: number; }

// One sequence per stream and attempt. Never join by index, upload order or wall clock.
function sequence(clips: VideoChunkDto[], stream: 'camera' | 'desk') {
  const rows: Sample[] = [];
  const edges: {at:number; delta:number}[] = [];
  for (const clip of clips) {
    const range = captureRange(clip);
    const review = clip.cameraReview;
    if (!range || clip.metadata?.stream !== stream) continue;
    edges.push({at:range.start, delta:1}, {at:range.start + range.duration, delta:-1});
    if (!review?.motion ||
        (review.status !== 'clear' && review.status !== 'review')) continue;
    const samples = new Map<number, Sample>();
    for (const key of Object.keys(review.motion) as (keyof MotionTimes)[]) {
      for (const second of review.motion[key] ?? []) {
        if (!Number.isInteger(second) || second < 0 || second >= range.duration) continue;
        let row = samples.get(second);
        if (!row) {
          row = {at: range.start + second, flags: new Set(), clip};
          samples.set(second, row);
        }
        row.flags.add(key);
      }
    }
    rows.push(...samples.values());
  }
  // An overlapping clip can lack analysis entirely. Count the intervals, not the hints.
  edges.sort((a,b) => a.at-b.at);
  let edge = 0, active = 0;
  return rows.sort((a,b) => a.at - b.at).filter(row => {
    while (edge < edges.length && edges[edge].at <= row.at) active += edges[edge++].delta;
    return active === 1;
  });
}

function lowerBound(rows: Sample[], at: number) {
  let left = 0, right = rows.length;
  while (left < right) {
    const mid = (left + right) >>> 1;
    if (rows[mid].at < at) left = mid + 1;
    else right = mid;
  }
  return left;
}

// Match the nearest face sample within half a second. Reject ambiguity from overlapping files.
function aligned(rows: Sample[], at: number) {
  const i = lowerBound(rows, at);
  const a = rows[i-1], b = rows[i];
  const nearest = a && (!b || at-a.at <= b.at-at) ? a : b;
  if (!nearest || Math.abs(nearest.at-at) > .5) return;
  if (a && b && a.clip !== b.clip && at-a.at <= .5 && b.at-at <= .5) return;
  const range = captureRange(nearest.clip)!;
  if (at < range.start || at >= range.start + range.duration) return;
  return nearest;
}

export class PairedMotion {
  private readonly face: Sample[];
  private readonly desk: Sample[];
  private readonly descriptions = new WeakMap<PaperChange, string>();
  readonly gaps: ContextGap[] = [];

  constructor(camera: VideoChunkDto[], desk: VideoChunkDto[]) {
    this.face = sequence(camera, 'camera');
    this.desk = sequence(desk, 'desk');
    let count = 0;
    let previous: Sample | undefined;
    let pageSeen = false;
    for (const sample of this.desk) {
      if (previous?.clip !== sample.clip || Math.abs(sample.at - previous.at - 1) > .001) {
        count = 0;
        pageSeen = false;
      }
      previous = sample;
      const front = aligned(this.face, sample.at);
      const flags = sample.flags;
      if (flags.has('page')) pageSeen = true;
      if (!pageSeen || !front?.flags.has('face') || !front.flags.has('headLowered') || !flags.has('desk') || flags.has('page') ||
          flags.has('handNearPage') || aligned(this.desk, sample.at) !== sample) {
        count = 0;
        continue;
      }
      count++;
      if (count === 12) this.gaps.push({start: sample.at - 11, end: sample.at});
      else if (count > 12) this.gaps[this.gaps.length-1].end = sample.at;
    }
  }

  describe(change: PaperChange): string {
    let text = this.descriptions.get(change);
    if (text == null) {
      text = this.compare(change);
      this.descriptions.set(change, text);
    }
    return text;
  }

  private compare({before, after}: PaperChange): string {
    const unknown = 'Insufficient paired samples';
    if (!(before >= 0 && after > before && after-before <= 4.001)) return unknown;
    const first = aligned(this.desk, before);
    const last = aligned(this.desk, after);
    if (!first?.flags.has('page') || !last?.flags.has('page') || first.clip !== last.clip ||
        Math.abs(first.at-before) > .001 || Math.abs(last.at-after) > .001) return unknown;
    const cues = new Set<keyof MotionTimes>();
    let prev: Sample | undefined;
    let previousFace: Sample | undefined;
    for (let i = lowerBound(this.desk, first.at); i < this.desk.length && this.desk[i].at <= last.at; i++) {
      const row = this.desk[i];
      const face = aligned(this.face, row.at);
      if (!face?.flags.has('face') || previousFace === face || !row.flags.has('desk') || row.clip !== first.clip ||
          aligned(this.desk, row.at) !== row ||
          (prev && Math.abs(row.at - prev.at - 1) > .001)) return unknown;
      for (const key of [...face.flags, ...row.flags]) cues.add(key);
      prev = row;
      previousFace = face;
    }
    const labels = [
      cues.has('headLowered') ? 'Head tilted down' : cues.has('headMoved') ? 'Head moved' : 'Face visible',
      cues.has('shouldersMoved') ? 'Shoulder position changed' : '',
      cues.has('handMoved') ? 'Hand moved near page' : cues.has('handNearPage') ? 'Hand near page' : 'Hand movement unconfirmed',
    ];
    return labels.filter(Boolean).join(' · ');
  }
}
