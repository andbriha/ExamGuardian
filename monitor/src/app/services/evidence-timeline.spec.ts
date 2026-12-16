import { findEvidenceChunk, timelineMarkers } from './evidence-timeline';
import { VideoChunkDto } from './violation.service';

describe('Evidence timeline', () => {
  const chunks: VideoChunkDto[] = [
    {chunkIndex: 1, fileName: '1.mp4', sizeBytes: 1, url: '/1', metadata: {startOffsetSeconds: 4, durationSeconds: 58, stream: 'camera'}},
    {chunkIndex: 3, fileName: '3.mp4', sizeBytes: 1, url: '/3', metadata: {startOffsetSeconds: 124, durationSeconds: 19, stream: 'camera'}}
  ];
  it('uses capture ranges rather than presumed minute boundaries', () => {
    expect(findEvidenceChunk(chunks,61)?.chunkIndex).toBe(1);
    expect(findEvidenceChunk(chunks,130)?.chunkIndex).toBe(3);
  });
  it('does not substitute another chunk for missing evidence', () => {
    expect(findEvidenceChunk(chunks,90)).toBeUndefined();
    expect(findEvidenceChunk(chunks,143)).toBeUndefined();
  });
  it('keeps legacy evidence with unknown timing outside automatic seeks', () => {
    expect(findEvidenceChunk([{chunkIndex: 1,fileName:'old.mp4',sizeBytes:1,url:'/old'}],4)).toBeUndefined();
  });

  it('uses the start of the selected clip for labels and marker positions', () => {
    const event = {relativeTimestampSeconds: 130};
    const markers = timelineMarkers([event], chunks[1], 20);
    expect(markers).toEqual([{event, offset: 6, percent: 30}]);
  });

  it('includes the first instant but excludes gaps and the end boundary', () => {
    const events = [90, 124, 142, 143].map(relativeTimestampSeconds => ({relativeTimestampSeconds}));
    const markers = timelineMarkers(events, chunks[1], 0);
    expect(markers.map(m => m.offset)).toEqual([0, 18]);
    expect(markers[1].percent).toBeCloseTo(18 / 19 * 100);
  });

  it('does not place markers without a known capture interval', () => {
    const events = [{relativeTimestampSeconds: 7}];
    expect(timelineMarkers(events, undefined, 10)).toEqual([]);
    expect(timelineMarkers(events, {...chunks[0], metadata: undefined}, 10)).toEqual([]);
  });
});
