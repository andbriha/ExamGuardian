import { of, Subject, throwError } from 'rxjs';
import { EvidencePlayer } from './evidence-player';
import type { VideoChunkDto, ViolationService } from './violation.service';

function clip(index: number, url: string, start = 0): VideoChunkDto {
  return {
    chunkIndex: index,
    url,
    sizeBytes: 1,
    fileName: index + '.mp4',
    metadata: { stream: 'camera', startOffsetSeconds: start, durationSeconds: 60 },
  };
}

describe('EvidencePlayer', () => {
  function setup() {
    const api = jasmine.createSpyObj<ViolationService>('video', ['getVideoChunks']);
    const video = document.createElement('video');
    spyOnProperty(video, 'duration').and.returnValue(60);
    const play = spyOn(video, 'play').and.resolveTo();
    const pause = spyOn(video, 'pause');
    const player = new EvidencePlayer(api, () => video, () => {});
    return { player, api, video, play, pause };
  }

  it('advances across a clip boundary without skipping missing time', () => {
    const {player, api, video} = setup();
    api.getVideoChunks.and.returnValue(of([clip(1, 'one', 5), clip(2, 'two', 65), clip(5, 'after', 150)]));
    player.load(1, 'camera');
    player.advance();
    expect(player.url).toBe('two');
    expect(player.attemptTime).toBe(65);
    player.onMetadataLoaded();
    player.advance();
    expect(player.inGap).toBeTrue();
    expect(player.attemptTime).toBe(125);
    player.followCompanion(124.997, true);
    expect(player.inGap).toBeTrue();
    expect(player.attemptTime).toBe(125);
    player.followCompanion(142, true);
    expect(player.attemptTime).toBe(142);
    player.followCompanion(152, true);
    expect(player.inGap).toBeFalse();
    expect(player.url).toBe('after');
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(2);
  });

  it('restores the same clip after an uncovered seek and waits for metadata', () => {
    const {player, api, video, pause} = setup();
    api.getVideoChunks.and.returnValue(of([clip(1, 'face', 12)]));
    player.load(1, 'camera');
    player.onMetadataLoaded();
    expect(player.seekToEvent(9, false)).toBeFalse();
    expect(pause).toHaveBeenCalled();
    expect(player.seekToEvent(20, false)).toBeTrue();
    expect(player.attemptTime).toBe(20);
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(8);
    player.clear();
    expect(player.attemptTime).toBeUndefined();
  });

  it('pauses paper comparisons across segments even when the clip list arrives late', () => {
    const {player, api, video, pause, play} = setup();
    const listing = new Subject<VideoChunkDto[]>();
    api.getVideoChunks.and.returnValue(listing);
    player.load(7, 'camera');
    player.seekToEvent(65, false);
    listing.next([clip(1, 'first'), clip(2, 'second', 60)]);
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(5);
    expect(pause).toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
    player.seekToEvent(66);
    expect(play).toHaveBeenCalled();
  });

  it('aligns the desk view by time even when its chunk numbers differ', () => {
    const {player, api, video} = setup();
    api.getVideoChunks.and.returnValues(of([clip(1, 'face', 60)]), of([clip(4, 'desk', 77)]));
    player.load(7, 'camera');
    player.seekToEvent(92);
    player.load(7, 'desk', player.captureTime);
    player.onMetadataLoaded();
    expect(api.getVideoChunks).toHaveBeenCalledWith(7, 'desk');
    expect(player.index).toBe(4);
    expect(video.currentTime).toBe(15);
  });

  it('keeps the cursor when a refresh removes the current recording', () => {
    const {player, api} = setup();
    api.getVideoChunks.and.returnValues(of([clip(1, 'face', 5)]), of([clip(2, 'next', 70)]));
    player.load(1, 'camera', 34);
    player.onMetadataLoaded();
    player.refresh();
    expect(player.inGap).toBeTrue();
    expect(player.attemptTime).toBe(34);
  });

  it('waits for metadata before seeking into the next recording', () => {
    const { player, api, video, play } = setup();
    api.getVideoChunks.and.returnValue(of([clip(1, 'first'), clip(2, 'second', 60)]));
    player.load(7, 'camera');
    player.onMetadataLoaded();
    player.setSpeed(1.5);
    expect(player.seekToEvent(100)).toBeTrue();
    expect(video.currentTime).toBe(0);
    expect(player.captureTime).toBe(100);
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(40);
    expect(video.playbackRate).toBe(1.5);
    expect(play).toHaveBeenCalledTimes(1);
  });

  it('discards a pending seek on manual clip selection', () => {
    const { player, api, video, play } = setup();
    api.getVideoChunks.and.returnValue(of([clip(1, 'first'), clip(2, 'second', 60)]));
    player.load(1, 'camera', 40);
    player.selectChunk(2);
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(0);
    expect(play).not.toHaveBeenCalled();
  });

  it('renews a URL once and restores the paused position without starting playback', () => {
    const { player, api, video, play, pause } = setup();
    api.getVideoChunks.and.returnValues(of([clip(1, 'expired')]), of([clip(1, 'renewed')]));
    player.load(7, 'screen');
    video.currentTime = 23;
    player.onVideoError();
    expect(player.url).toBe('renewed');
    video.currentTime = 0;
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(23);
    expect(pause).toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
    player.onVideoError();
    expect(api.getVideoChunks).toHaveBeenCalledTimes(2);
    expect(player.error).not.toBe('');
  });

  it('preserves an observation seek if the URL expires before metadata arrives', () => {
    const { player, api, video, play } = setup();
    api.getVideoChunks.and.returnValues(of([clip(2, 'expired', 45)]), of([clip(2, 'new', 45)]));
    player.load(2, 'camera', 55);
    player.onVideoError();
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(10);
    expect(play).toHaveBeenCalled();
  });

  it('cancels renewal even when the other stream has the same URL and index', () => {
    const { player, api } = setup();
    const old = new Subject<VideoChunkDto[]>();
    const same = of([clip(1, 'same')]);
    api.getVideoChunks.and.returnValues(same, old, same);
    player.load(7, 'camera');
    player.onVideoError();
    player.onVideoError();
    expect(old.observed).toBeTrue();
    expect(api.getVideoChunks).toHaveBeenCalledTimes(2);
    player.load(7, 'screen');
    expect(old.observed).toBeFalse();
    old.next([clip(1, 'stale')]);
    expect(player.url).toBe('same');
    expect(player.error).toBe('');
  });

  it('cancels a background refresh when leaving a session', () => {
    const { player, api } = setup();
    const refresh = new Subject<VideoChunkDto[]>();
    api.getVideoChunks.and.returnValues(of([clip(1, 'first')]), refresh);
    player.load(1, 'camera');
    player.refresh();
    player.refresh();
    expect(api.getVideoChunks).toHaveBeenCalledTimes(2);
    expect(refresh.observed).toBeTrue();
    player.clear();
    expect(refresh.observed).toBeFalse();
    expect(player.hasVideo).toBeFalse();
    expect(player.chunks).toEqual([]);
  });

  it('uses the most recent observation selected during loading', () => {
    const { player, api, video } = setup();
    const pending = new Subject<VideoChunkDto[]>();
    api.getVideoChunks.and.returnValue(pending);
    player.load(7, 'camera', 3);
    player.seekToEvent(65);
    pending.next([clip(1, 'first'), clip(2, 'second', 60)]);
    expect(player.url).toBe('second');
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(5);
  });

  it('seeks once when a missing live clip arrives and keeps subsequent manual playback', () => {
    const { player, api, video, play } = setup();
    const first = clip(1, 'first');
    const complete = of([first, clip(2, 'second', 60)]);
    api.getVideoChunks.and.returnValues(of([first]), complete, complete);
    player.load(9, 'camera', 73);
    expect(player.inGap).toBeTrue();
    player.refresh();
    player.onMetadataLoaded();
    expect(player.url).toBe('second');
    expect(video.currentTime).toBe(13);
    video.currentTime = 25;
    player.refresh();
    expect(video.currentTime).toBe(25);
    expect(play).toHaveBeenCalledTimes(1);
  });

  it('does not jump to a late clip after the teacher manually seeks', () => {
    const { player, api, video } = setup();
    const first = clip(1, 'first');
    api.getVideoChunks.and.returnValues(of([first]), of([first, clip(2, 'second', 60)]));
    player.load(5, 'camera', 78);
    player.onMetadataLoaded();
    player.seekToSeconds(9);
    player.refresh();
    expect(player.url).toBe('first');
    expect(video.currentTime).toBe(9);
    expect(player.error).toBe('');
  });

  it('honors a newer seek while access is being renewed', () => {
    const { player, api, video } = setup();
    const renewal = new Subject<VideoChunkDto[]>();
    api.getVideoChunks.and.returnValues(of([clip(1, 'old')]), renewal);
    player.load(5, 'camera');
    player.onMetadataLoaded();
    player.onVideoError();
    player.seekToEvent(33);
    renewal.next([clip(1, 'new')]);
    renewal.complete();
    player.onMetadataLoaded();
    expect(video.currentTime).toBe(33);
  });

  it('loads the first available recording after a failed initial request', () => {
    const { player, api } = setup();
    api.getVideoChunks.and.returnValues(throwError(() => new Error('offline')), of([clip(3, 'ready')]));
    player.load(9, 'screen');
    expect(player.error).not.toBe('');
    player.refresh();
    expect(player.url).toBe('ready');
    expect(player.error).toBe('');
  });
});
