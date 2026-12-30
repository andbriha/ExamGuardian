import { PairedMotion } from './paired-motion';
import { MotionTimes, VideoChunkDto } from '../services/violation.service';
import { buildTracks } from './attempt-tracks';

function clip(stream: string, start: number, motion: MotionTimes, chunkIndex = 1): VideoChunkDto {
  return { chunkIndex, fileName: '', url: '', sizeBytes: 1,
    metadata: {stream, startOffsetSeconds: start, durationSeconds: 20},
    cameraReview: {status: 'clear', intervals: [], motion} };
}
const change = {before: 30, after: 33};
const desk = clip('desk', 30, {desk:[0,1,2,3], page:[0,3], handNearPage:[1,2], handMoved:[2]}, 8);
const face = clip('camera', 28.25, {face:[2,3,4,5], headMoved:[3], shouldersMoved:[3]}, 2);
const unknown = 'Insufficient paired samples';

describe('Paired motion context', () => {
  it('uses capture times, including delayed and out-of-order uploads, without creating reviews', () => {
    const camera = [clip('camera', 100, {}), face];
    const media = {...desk, cameraReview: {...desk.cameraReview!,
      paper: {visibleSamples: 3, comparisons: 2, changes: [{before:0, after:3}]}}};
    const result = buildTracks({camera, desk:[media], observations:[], questions:[], logging:false, duration:0});
    expect(result.tracks.find(t => t.label === 'Paper')?.spans[0].label)
      .toBe('Paper change · Head moved · Shoulder position changed · Hand moved near page');
    expect(result.marks.length).toBe(0);
  });

  it('withholds comparisons for overlaps, gaps, unavailable frames or untrusted timing', () => {
    for (const camera of [[], [face,face], [face,{...face,cameraReview:undefined}], [clip('camera',30,{face:[0,2,3]})],
        [{...face, metadata:undefined}], [clip('camera',31,{face:[0,1,2]})]]) {
      expect(new PairedMotion(camera, [desk]).describe(change)).toBe(unknown);
    }
    expect(new PairedMotion([face], [desk,desk]).describe(change)).toBe(unknown);
    expect(new PairedMotion([face], [clip('desk',30,{page:[0,3],desk:[0,1,3]})]).describe(change)).toBe(unknown);
  });

  it('does not infer hand movement or an object from a head tilt', () => {
    const tilted = clip('camera', 30, {face:[0,1,2,3],headLowered:[1,2]});
    const writing = clip('desk', 30, {desk:[0,1,2,3],page:[0,1,2,3]});
    const pair = new PairedMotion([tilted], [writing]);
    expect(pair.describe(change)).toBe('Head tilted down · Hand movement unconfirmed');
    expect(pair.gaps).toEqual([]);
  });

  it('requires a previously visible page and a sustained loss of context with no gaps', () => {
    const seconds = Array.from({length:16}, (_,i) => i);
    const camera = [clip('camera',10,{face:seconds,headLowered:seconds})];
    const compare = (motion: MotionTimes) => new PairedMotion(camera,[clip('desk',10,motion)]).gaps;
    expect(compare({desk:seconds, page:[0]})).toEqual([{start:11,end:25}]);
    expect(compare({desk:seconds})).toEqual([]);
    expect(compare({desk:seconds, page:[0,6]})).toEqual([]);
    expect(compare({desk:seconds, page:[0],handNearPage:[8]})).toEqual([]);
    expect(compare({desk:seconds.filter(x => x!==8), page:[0]})).toEqual([]);
  });
});
