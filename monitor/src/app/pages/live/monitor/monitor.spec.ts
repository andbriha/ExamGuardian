import { of, Subject, throwError } from 'rxjs';
import { HttpResponse } from '@angular/common/http';
import { MonitorComponent } from './monitor';

describe('Camera preview polling', () => {
  const frame = new HttpResponse({body: new Blob(['frame'])});
  function setup() {
    const getPreview = jasmine.createSpy('getPreview');
    const component = new MonitorComponent({} as never, {} as never,
      {getVideoChunks: () => of([]), getBySession: () => of([])} as never,
      {getPreview} as never, {detectChanges: () => {}} as never);
    return {component, getPreview};
  }

  it('cancels a pending preview when switching participants', () => {
    const {component, getPreview} = setup();
    const pending = new Subject<HttpResponse<Blob>>();
    getPreview.and.returnValues(pending, of(frame));
    component.selectSession({sessionId: 1} as never);
    component.refreshPreview();
    expect(pending.observed).toBeTrue();
    component.selectSession({sessionId: 2} as never);
    expect(pending.observed).toBeFalse();
    component.refreshPreview();
    expect(getPreview.calls.mostRecent().args).toEqual([2]);
    component.ngOnDestroy();
  });

  it('retries a failed final frame and stops polling after success', () => {
    const {component, getPreview} = setup();
    getPreview.and.returnValues(throwError(() => new Error()), of(frame));
    component.selectedSession = {sessionId: 1, isFinished: true} as never;
    component.refreshPreview();
    component.refreshPreview();
    component.refreshPreview();
    expect(getPreview).toHaveBeenCalledTimes(2);
    expect(component.previewUrl).toBeTruthy();
    component.ngOnDestroy();
  });

  it('fetches a final frame even if the last live request finishes after submission', () => {
    const {component, getPreview} = setup();
    const pending = new Subject<HttpResponse<Blob>>();
    getPreview.and.returnValues(pending, of(frame));
    component.selectedSession = {sessionId: 1, isFinished: false} as never;
    component.refreshPreview();
    component.selectedSession = {sessionId: 1, isFinished: true} as never;
    component.refreshPreview();
    expect(getPreview).toHaveBeenCalledTimes(1);
    pending.next(frame);
    pending.complete();
    component.refreshPreview();
    component.refreshPreview();
    expect(getPreview).toHaveBeenCalledTimes(2);
    component.ngOnDestroy();
  });
});

describe('Monitor session integrity', () => {
  it('retains the last roster on failure and clears it after a successful empty response', () => {
    const getLiveAttempts = jasmine.createSpy().and.returnValues(
      of([{ id: 7, studentId: 'one', examId: 5 }, { id: 8, studentId: 'two', examId: 6 }]),
      throwError(() => new Error('offline')),
      of([]),
    );
    const api = {
      getVideoChunks: () => of([]),
      getBySession: () => of([]),
      getUnreviewed: () => of([{ id: 4, examSessionId: 7, violationType: 'book' }]),
    };
    const page = new MonitorComponent({} as never, {getById: () => of({})} as never,
      api as never, {getLiveAttempts} as never, {detectChanges: () => {}} as never);
    page.examId = '5';
    page.loadData();
    expect(page.students.map(s => s.sessionId)).toEqual([7]);
    page.loadData();
    expect(page.rosterError).toBeTruthy();
    expect(page.selectedSession?.sessionId).toBe(7);
    expect(page.queue.alerts().length).toBe(1);
    page.loadData();
    expect(page.rosterError).toBe('');
    expect(page.selectedSession).toBeNull();
    expect(page.queue.alerts()).toEqual([]);
    page.ngOnDestroy();
  });

  it('does not invent sessions or attach another exam observations to an empty exam', () => {
    const component=new MonitorComponent({} as never,{getById: () => of({id:5,title:'Exam',durationMinutes:60})} as never,
      {getUnreviewed: () => of([{id:1,examSessionId:999,violationType:'test',confidence:1,relativeTimestampSeconds:0,timestamp:'2026-10-14T12:00:00Z'}])} as never,
      {getLiveAttempts: () => of([])} as never,{detectChanges: () => {}} as never);
    component.examId='5'; component.loadData();
    expect(component.students).toEqual([]); expect(component.queue.alerts()).toEqual([]);
  });
});

describe('Live recording selection', () => {
  it('cancels a previous participant recording request on selection', () => {
    const old = new Subject<unknown>();
    const observations = new Subject<unknown>();
    const api = {
      getVideoChunks: jasmine.createSpy().and.returnValues(old, of([{ chunkIndex: 1, url: 'second' }])),
      getBySession: jasmine.createSpy().and.returnValues(observations, of([])),
    };
    const component = new MonitorComponent({} as never, {} as never,
      api as never, {} as never, { detectChanges: () => {} } as never);
    component.selectSession({ sessionId: 1 } as never);
    expect(old.observed).toBeTrue();
    component.selectSession({ sessionId: 2 } as never);
    expect(old.observed).toBeFalse();
    expect(observations.observed).toBeFalse();
    expect(component.player.url).toBe('second');
    component.ngOnDestroy();
  });
});
