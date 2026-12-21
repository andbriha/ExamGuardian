import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { RecordingContext } from './recording-context';
import { EvidencePlayer } from './evidence-player';
import { ViolationService } from './violation.service';

describe('Recording context', () => {
  it('reuses journal actions on a paper exam and offers a timed desk view when the face is missing', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(RecordingContext);
    const context = fixture.componentInstance;
    const player = new EvidencePlayer(TestBed.inject(ViolationService), () => undefined, () => {});
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('player', player);
    fixture.componentRef.setInput('screen', false);
    fixture.componentRef.setInput('desk', true);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    http.expectOne('/api/video/12/chunks?stream=desk').flush([{
      chunkIndex: 4, url: '/desk', metadata: {startOffsetSeconds: 30, durationSeconds: 30, stream: 'desk'},
      cameraReview: {status: 'clear', intervals: [], paper: {comparisons: 1, changes: [{before: 5, after: 6}]}},
    }]);
    http.expectOne('/api/video/12/timeline/questions').flush({
      sessionId: 12, enabled: true, isFinished: true,
      questions: [{id: 7, number: 1, saved: false, savedAt: null}],
      events: [{time: 32, question: 1, activity: 'question'}, {time: 36, question: 1, activity: 'answer'}],
    });
    expect(context.paperChanges[0].actions[0].time).toBe(36);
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
