import { buildTracks, lastVisit, momentAt, Sources } from './attempt-tracks';
import { questionHistory } from './question-history';
import { VideoChunkDto } from '../services/violation.service';

const face: VideoChunkDto = {
  chunkIndex: 4, url: '/4', fileName: '4.mp4', sizeBytes: 10,
  metadata: {stream: 'camera', startOffsetSeconds: 5, durationSeconds: 12},
  cameraReview: {status: 'pending', intervals: []},
};
const sources: Sources = {
  duration: 25, camera: [face], logging: false, observations: [], questions: [],
};

describe('Attempt tracks', () => {
  it('labels a screen-only recording without an empty face lane', () => {
    const screen = {...face, metadata: {...face.metadata!, stream: 'screen' as const}};
    const timeline = buildTracks({...sources, camera: undefined, screen: [screen]});
    expect(timeline.tracks.map(t => t.label)).toEqual(['Screen']);
  });

  it('uses the clip offset for both moments when motion repeats', () => {
    const camera: VideoChunkDto = {...face, cameraReview: {status: 'review',
      intervals: [{start: 7, end: 11, reason: 'repeated_motion', earlierStart: 1}]}};
    const {marks} = buildTracks({...sources, camera: [camera]});
    expect(marks[0].start).toBe(12);
    expect(marks[0].label).toContain('Similar motion repeated · compare 0:06');
  });
  it('projects desk marks and paper changes from the desk clock and separates pending analysis', () => {
    const desk: VideoChunkDto = {...face, metadata: {stream: 'desk', startOffsetSeconds: 11, durationSeconds: 7},
      cameraReview: {status: 'review', intervals: [{start: 4, end: 9, reason: 'unclear'}],
        paper: {visibleSamples: 3, comparisons: 2, changes: [{before: 1, after: 2}]}}};
    const {tracks, marks, duration} = buildTracks({...sources, desk: [desk]});
    expect(duration).toBe(25);
    expect(marks[0]).toEqual(jasmine.objectContaining({start: 15, end: 18, view: 'desk'}));
    expect(tracks.find(t => t.label === 'Paper')?.spans[0].start).toBe(13);
    expect(tracks.find(t => t.label === 'Face AI')?.spans[0].kind).toBe('pending');
    expect(tracks.some(t => t.label === 'Screen')).toBeFalse();
  });

  it('keeps observations even without a timed recording', () => {
    const {marks, duration, untimed} = buildTracks({...sources, camera: [{...face,metadata: undefined}],
      observations: [{id: 1, eventId: 'event', timestamp: '', isReviewed: false, reviewDecision: 'Pending',
        examSessionId: 1, confidence: 1, violationType: 'looking_down', relativeTimestampSeconds: 33}]});
    expect(untimed).toBe(1);
    expect(marks[0].observation?.id).toBe(1);
    expect(duration).toBe(33);
  });

  it('shows a save after a gap without extending the last recorded question', () => {
    const questions = questionHistory({sessionId: 1, enabled: true, isFinished: true,
      questions: [{id: 22, number: 1, prompt: '', saved: true, savedAt: 41}],
      events: [{time: 3, question: 1, activity: 'question'}, {time: 7, question: 1, activity: 'answer'},
        {time: 20, question: 1, activity: 'context'}]});
    const {actions, visits, duration} = buildTracks({...sources, logging: true, questions});
    expect(actions.map(s => s.start)).toEqual([7,41]);
    expect(actions[1].kind).toBe('save');
    expect(duration).toBe(41);
    expect(momentAt(visits, 6)?.question).toBe(1);
    expect(momentAt(visits, 10)).toBeUndefined();
    expect(lastVisit(visits, 10)?.end).toBe(7);
    expect(lastVisit(visits, 2)).toBeUndefined();
    expect(momentAt(visits, 41)).toBeUndefined();
  });
});
