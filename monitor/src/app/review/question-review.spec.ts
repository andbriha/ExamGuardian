import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { QuestionReview } from './question-review';
import { Journal, questionHistory } from './question-history';
import { preset } from '../services/proctoring';
import { liveRoster, sessionFilters, section } from '../pages/live/monitor/live-roster';

function source(): Journal {
  return {
    sessionId: 12, enabled: true, isFinished: false,
    questions: [91, 37, 44].map((id, i) => ({
      id, number: i + 1, prompt: 'Prompt ' + id, saved: i === 1, savedAt: i === 1 ? 40 : null,
    })),
    events: [
      {time: 1, question: 1, activity: 'question'},
      {time: 6, question: 1, activity: 'context'},
      {time: 7, question: 2, activity: 'question'},
      {time: 8, question: 2, activity: 'answer'},
      {time: 9, question: 1, activity: 'question'},
      {time: 15, question: 1, activity: 'answer'},
      {time: 35, question: 1, activity: 'context'},
    ],
  };
}

describe('Question review', () => {
  it('excludes even a short device pause from question coverage', () => {
    const [first] = questionHistory({...source(), events: [
      {time: 1, question: 1, activity: 'question'},
      {time: 3, question: 1, activity: 'inputPaused'},
      {time: 6, question: 1, activity: 'inputResumed'},
      {time: 8, question: 1, activity: 'answer'}
    ]});
    expect(first.coveredSeconds).toBe(4);
    expect(first.returns).toBe(0);
    expect(first.intervals.length).toBe(2);
  });

  it('keeps evidence gaps separate from returns and never equates edits with saves', () => {
    const [first, second, third] = questionHistory(source());
    expect(first.returns).toBe(1);
    expect(first.coveredSeconds).toBe(11);
    expect(first.intervals.map(s => [s.start, s.end])).toEqual([[1,6],[9,15],[35,35]]);
    expect(first.intervals[2].gapBefore).toBeTrue();
    expect(first.saved).toBeFalse();
    expect(second.intervals[0].actions[0].time).toBe(8);
    expect(second.savedAt).toBe(40);
    expect(third.intervals).toEqual([]);
  });

  it('follows playback locally until the teacher pins a question', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(QuestionReview);
    const component = fixture.componentInstance;
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    http.expectOne('/api/video/12/timeline/questions').flush(source());
    fixture.componentRef.setInput('playbackQuestion', 2);
    fixture.detectChanges();
    expect(component.selected?.number).toBe(2);
    component.inspect(component.questions()[2]);
    fixture.componentRef.setInput('playbackQuestion', 1);
    fixture.detectChanges();
    expect(component.selected?.number).toBe(3);
    component.followPlayback();
    expect(component.selected?.number).toBe(1);
    http.verify();
    fixture.destroy();
  });

  it('opens the first late answer still waiting for review and keeps it pinned', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(QuestionReview);
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('finished', true);
    fixture.detectChanges();
    const model = fixture.componentInstance;
    model.reveal(true);
    http.expectOne('/api/video/12/timeline/questions').flush({...source(), lateAnswers: [
      {questionId: 91, accepted: false}, {questionId: 44, accepted: null}
    ]});
    model.playbackQuestion = 2;
    expect(model.selected?.id).toBe(44);
    model.reasons[44] = 'Checking the upload';
    expect(model.hasDraft).toBeTrue();
    fixture.destroy();
  });

  it('requires a reason and reloads the server answer after keeping the original', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(QuestionReview);
    fixture.componentRef.setInput('sessionId', 12);
    fixture.componentRef.setInput('finished', true);
    fixture.componentRef.setInput('logging', true);
    fixture.detectChanges();
    const url = '/api/video/12/timeline/questions';
    const change = {questionId: 91, original: ['A'], proposed: ['B'], editTime: 15, accepted: null};
    http.expectOne(url).flush({...source(), lateAnswers: [change]});
    const model = fixture.componentInstance;
    model.reasons[91] = ' ';
    model.decide(91, false);
    http.expectNone(() => true);
    model.reasons[91] = 'Recording inconclusive';
    model.decide(91, true);
    http.expectNone(() => true);
    model.decide(91, false);
    model.decide(91, true);
    const decision = http.expectOne(url + '/91/decision');
    expect(decision.request.body).toEqual({accept: false, reason: 'Recording inconclusive'});
    decision.flush(null);
    http.expectOne(url).flush({...source(), lateAnswers: [{...change, accepted: false}]});
    expect(model.pending).toBe(0);
    expect(model.late.get(91)?.accepted).toBeFalse();
    http.verify();
    fixture.destroy();
  });

  it('loads only on demand and cancels stale sessions before displaying another student', () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()]});
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(QuestionReview);
    const component = fixture.componentInstance;
    fixture.componentRef.setInput('sessionId', 12);
    fixture.detectChanges();
    http.expectNone(() => true);
    const view = fixture.nativeElement as HTMLElement;
    view.querySelector<HTMLButtonElement>('.toggle')!.click();
    http.expectOne('/api/video/12/timeline/questions').flush(source());
    fixture.detectChanges();
    expect(view.textContent).toContain('Prompt 91');
    const seek = spyOn(component.seek, 'emit');
    view.querySelector<HTMLButtonElement>('.actions button')!.click();
    expect(seek).toHaveBeenCalledWith(15);
    component.refresh();
    const old = http.expectOne('/api/video/12/timeline/questions');
    fixture.componentRef.setInput('sessionId', 14);
    fixture.detectChanges();
    expect(old.cancelled).toBeTrue();
    expect(view.textContent).not.toContain('Prompt 91');
    http.expectOne('/api/video/14/timeline/questions').flush({...source(), sessionId: 14, enabled: false, events: []});
    fixture.detectChanges();
    expect(view.textContent).toContain('logging was off');
    http.verify();
  });

  it('distinguishes missing camera observations from intentionally silent modules', () => {
    const now = Date.now();
    const attempts = (['Light','Standard','Verified'] as const).map((profile, index) => ({
      id: index + 1, examId: 1, studentName: profile, studentId: String(index),
      proctoring: preset(profile), lastSeenAt: new Date(now).toISOString(),
      startTime: new Date(now - 120000).toISOString(), isFinished: false, evidenceStatus: 'Pending',
      lastAnalysisAt: null, lastAudioAt: null, score: null, violationCount: 0, savedCount: 2, answerRevision: 3,
      pendingObservationCount: 0, confirmedObservationCount: 0
    }));
    const [light, standard, verified] = liveRoster(attempts, 1, now);
    expect(light.analysisStatus + light.identityStatus + light.audioStatus).toBe('');
    expect(light.savedCount).toBe(2);
    expect(light.answerRevision).toBe(3);
    expect(section(light)).toBe('In progress');
    expect(section(standard)).toBe('Technical issues');
    expect(standard.identityStatus + standard.audioStatus).toBe('');
    expect(verified.identityStatus).toContain('identity');
    expect(section({...verified, resumeRequested: true})).toBe('Requires action');
  });

  it('filters sessions, not the number of events, and ignores ordinary live uploads', () => {
    const attempts = [1,2,3].map(id => ({
      id, examId: 5, studentId: String(id), studentName: 'Student ' + id,
      status: id === 2 ? 'ResumeRequested' : 'InProgress',
      isFinished: id === 3, evidenceStatus: 'Pending', lastSeenAt: null,
      lastAnalysisAt: null, lastAudioAt: null, score: null, violationCount: 7,
      pendingObservationCount: id === 1 ? 3 : 0, confirmedObservationCount: 0,
    }));
    const rows = liveRoster(attempts, 5);
    expect(rows.filter(sessionFilters.delivery).map(s => s.sessionId)).toEqual([3]);
    expect(rows.filter(sessionFilters.resume).map(s => s.sessionId)).toEqual([2]);
    expect(rows.filter(sessionFilters.review).map(s => s.sessionId)).toEqual([1]);
  });
});
