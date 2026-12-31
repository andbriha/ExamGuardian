import { activityLabels } from '../services/paper-activity';
import { captureRange, stamp } from '../services/evidence-timeline';
import { VideoChunkDto, ViolationAlertDto } from '../services/violation.service';
import { getViolationLabel } from '../services/observation-presentation';
import { QuestionHistory } from './question-history';
import { PairedMotion } from './paired-motion';

export type TrackView = 'camera' | 'desk' | 'screen';
export interface Moment {
  start: number;
  end: number;
  label: string;
  view?: TrackView;
  observation?: ViolationAlertDto;
  question?: number;
  kind?: 'pending' | 'review' | 'save';
}
export interface Track { label: string; spans: Moment[]; view?: TrackView; }
export interface Sources {
  camera?: VideoChunkDto[];
  pairedMotion?: PairedMotion;
  desk?: VideoChunkDto[];
  screen?: VideoChunkDto[];
  observations: ViolationAlertDto[];
  questions: QuestionHistory[];
  logging: boolean;
  duration: number;
}

export const recordingReasons = {no_face: 'Face missing', multiple_faces: 'Multiple faces',
  repeated_motion: 'Similar motion repeated', desk_obscured: 'Desk view unclear',
  cell_phone: 'Possible phone', edge_candidate: 'Unidentified object at frame edge', unclear: 'Unclear image'};

export function visitMoments(questions: QuestionHistory[]): Moment[] {
  return questions.flatMap(q => q.intervals.map(span => ({
    start: span.start, end: span.end, question: q.number,
    label: 'Q' + q.number + (span.returned ? ' · Return' : ' · In view'),
  }))).sort((a,b) => a.start - b.start);
}

export function buildTracks(sources: Sources) {
  let duration = sources.duration;
  let untimed = 0;
  const tracks: Track[] = [];
  const visits = visitMoments(sources.questions);
  const actions: Moment[] = [];
  const samples: Moment[] = [];
  const paper: Moment[] = [];
  const paired = sources.desk?.length ? sources.pairedMotion ?? new PairedMotion(sources.camera ?? [], sources.desk) : null;
  const marks: Moment[] = [];
  const point = (time: number, label: string): Moment => ({start: time, end: time, label});

  for (const view of ['camera', 'desk', 'screen'] as const) {
    const clips = sources[view];
    if (!clips) continue;
    const label = {camera: 'Face', desk: 'Desk', screen: 'Screen'}[view];
    const spans: Moment[] = [];
    for (const clip of clips) {
      const range = captureRange(clip);
      if (!range) { untimed++; continue; }
      const { start } = range;
      const end = start + range.duration;
      spans.push({ start, end, view, label: label + ' · ' + stamp(start) + ' – ' + stamp(end) });
      const review = clip.cameraReview;
      if (!review || view === 'screen') continue;
      const checked = review.status === 'clear' || review.status === 'review';
      if (checked) {
        for (const item of review.intervals) {
          if (item.start < 0 || item.start >= range.duration || item.end < item.start) continue;
          const earlier = item.earlierStart;
          const compare = earlier != null && earlier >= 0 && earlier < item.start
            ? ' · compare ' + stamp(start + earlier) : '';
          marks.push({start: start + item.start, end: Math.min(end, start + item.end),
            label: label + ' · ' + recordingReasons[item.reason] + compare, view, kind: 'review'});
        }
        for (const change of review.paper?.changes ?? []) {
          if (change.after >= 0 && change.after < range.duration) {
            const detail = paired?.describe({before: start + change.before, after: start + change.after});
            paper.push({...point(start + change.after, detail ? 'Paper change · ' + detail : 'Paper change'), view});
          }
        }
      }
      samples.push({start, end, label: label + ' · ' + (checked ? 'Frames sampled' : review.status),
        view, kind: checked ? undefined : 'pending'});
    }
    tracks.push({label, spans, view});
  }

  for (const q of sources.questions) {
    for (const span of q.intervals) {
      for (const action of span.actions)
        actions.push(point(action.time, 'Q' + q.number + ' · ' + activityLabels[action.activity]));
    }
    if (q.savedAt != null)
      actions.push({...point(q.savedAt, 'Q' + q.number + ' · Server save'), kind: 'save'});
  }
  if (sources.logging || visits.length) {
    tracks.push({label: 'Questions', spans: visits}, {label: 'Actions', spans: actions});
  }
  if (paper.length) tracks.push({label: 'Paper', spans: paper, view: 'desk'});
  for (const view of ['camera', 'desk'] as const) {
    const spans = samples.filter(s => s.view === view);
    if (spans.length) tracks.push({label: view === 'camera' ? 'Face AI' : 'Desk AI', spans, view});
  }
  for (const observation of sources.observations) {
    marks.push({...point(observation.relativeTimestampSeconds, getViolationLabel(observation.violationType)),
      observation, kind: 'review'});
  }
  if (marks.length) tracks.push({label: 'Review', spans: marks});
  for (const track of tracks) {
    track.spans.sort((a,b) => a.start - b.start);
    for (const span of track.spans) duration = Math.max(duration, span.start, span.end);
  }
  return {tracks, duration: Math.ceil(duration), visits, actions, marks, untimed};
}

// Do not carry a question across a gap or infer a visit from a server receipt.
export function lastVisit(spans: Moment[], time: number): Moment | undefined {
  let lo = 0, hi = spans.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (spans[mid].start <= time) lo = mid + 1;
    else hi = mid;
  }
  return spans[lo - 1];
}

export function momentAt(spans: Moment[], time: number): Moment | undefined {
  const span = lastVisit(spans, time);
  return span && time <= span.end ? span : undefined;
}
