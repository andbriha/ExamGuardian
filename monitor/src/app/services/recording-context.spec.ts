import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { RecordingContext } from './recording-context';
import { EvidencePlayer } from './evidence-player';
import { ViolationService } from './violation.service';

describe('Recording context', () => {
  it('keeps question review available without loading video for a Light attempt', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(RecordingContext);
    const player = new EvidencePlayer(TestBed.inject(ViolationService), () => undefined, () => undefined);
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('player', player);
    fixture.componentRef.setInput('camera', false);
    fixture.componentRef.setInput('screen', false);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    http.expectOne('/api/video/12/timeline/questions').flush({
      sessionId: 12, enabled: true, isFinished: true, questions: [], events: [],
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('video')).toBeNull();
    expect(fixture.nativeElement.textContent).not.toContain('Waiting for a recording');
    expect(fixture.nativeElement.textContent).toContain('Review by question');
    http.verify();
    fixture.destroy();
  });

  it('distinguishes missing page coverage from zero changes on a visible page', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(RecordingContext);
    const player = new EvidencePlayer(TestBed.inject(ViolationService), () => undefined, () => undefined);
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('player', player);
    fixture.componentRef.setInput('desk', true);
    fixture.componentRef.setInput('screen', false);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    http.expectOne('/api/video/12/chunks?stream=desk').flush([{
      chunkIndex: 1, url: '/desk', metadata: {startOffsetSeconds: 0, durationSeconds: 8, stream: 'desk'},
      cameraReview: {status: 'review', samples: 8, intervals: [{reason: 'edge_candidate', start: 3, end: 5}],
        paper: {visibleSamples: 0, comparisons: 0, changes: []}},
    }]);
    http.expectOne('/api/video/12/timeline/questions').flush({
      sessionId: 12, enabled: true, isFinished: true, questions: [], events: [],
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('No comparisons available');
    expect(fixture.nativeElement.textContent).toContain('0 of 8 sampled frames');
    expect(fixture.nativeElement.textContent).toContain('Unidentified object at frame edge · 0:03–0:05');
    expect(fixture.nativeElement.textContent).not.toContain('Possible phone');
    expect(fixture.nativeElement.textContent).not.toContain('Paper changes (0)');
    http.verify();
    fixture.destroy();
  });

  it('reuses journal actions on a paper exam and offers a timed desk view when the face is missing', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(RecordingContext);
    const context = fixture.componentInstance;
    const player = new EvidencePlayer(TestBed.inject(ViolationService), () => undefined,
      () => fixture.changeDetectorRef.markForCheck());
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('player', player);
    fixture.componentRef.setInput('screen', false);
    fixture.componentRef.setInput('desk', true);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    http.expectOne('/api/video/12/chunks?stream=desk').flush([{
      chunkIndex: 4, url: '/desk', metadata: {startOffsetSeconds: 30, durationSeconds: 30, stream: 'desk'},
      cameraReview: {status: 'clear', intervals: [], motion:{desk:[5,6], page:[5,6], handMoved:[6]},
        paper: {comparisons: 1, changes: [{before: 5, after: 6}]}},
    }]);
    http.expectOne('/api/video/12/timeline/questions').flush({
      sessionId: 12, enabled: true, isFinished: true,
      questions: [{id: 7, number: 1, saved: false, savedAt: null}],
      events: [{time: 32, question: 1, activity: 'question'}, {time: 36, question: 1, activity: 'answer'}],
    });
    expect(context.paperChanges[0].actions[0].time).toBe(36);
    fixture.detectChanges();
    const caption = () => fixture.nativeElement.querySelector('.motion-context').textContent;
    expect(caption()).toContain('Insufficient paired samples');
    player.load(12, 'camera');
    http.expectOne('/api/video/12/chunks?stream=camera').flush([{chunkIndex:7, url:'/face', sizeBytes:1, fileName:'7.mp4',
      metadata:{stream:'camera', startOffsetSeconds:33, durationSeconds:10},
      cameraReview:{status:'clear',intervals:[],motion:{face:[2,3],headLowered:[3]}}}]);
    fixture.detectChanges();
    expect(caption()).toContain('Head tilted down · Hand moved near page');
    player.clear();
    context.select('camera');
    context.jump({time: 35}, false);
    expect(context.currentQuestion).toBe(1);
    expect(context.availableView).toBe('desk');
    context.seek({time: 36, play: false});
    expect(context.url).toBe('/desk');
    context.seek({time: 15, play: false});
    expect(context.url).toBe('');
    expect(context.currentQuestion).toBeUndefined();
    expect(context.nextRecording).toBe(30);
    http.verify();
    fixture.destroy();
  });
});
