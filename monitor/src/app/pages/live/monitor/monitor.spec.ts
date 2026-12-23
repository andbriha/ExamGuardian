import { of, Subject, throwError } from 'rxjs';
import { liveRoster } from './live-roster';
import { MonitorComponent } from './monitor';

describe('Monitor session integrity', () => {
  it('refreshes the roster every eight seconds and stops when the monitor closes', () => {
    const getLiveAttempts = jasmine.createSpy().and.returnValue(of([{ id: 7, examId: 5, studentId: 'one' }]));
    const route = { snapshot: { paramMap: { get: () => '5' }, queryParamMap: { get: () => null } } };
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const page = new MonitorComponent(route as never, {getById: () => of({})} as never,
      api as never, {getLiveAttempts} as never, {detectChanges: () => {}} as never);
    jasmine.clock().install();
    try {
      page.ngOnInit();
      jasmine.clock().tick(7999);
      expect(getLiveAttempts).toHaveBeenCalledTimes(1);
      jasmine.clock().tick(1);
      expect(getLiveAttempts).toHaveBeenCalledTimes(2);
      expect(page.selectedSession?.sessionId).toBe(7);
      page.ngOnDestroy();
      jasmine.clock().tick(8000);
      expect(getLiveAttempts).toHaveBeenCalledTimes(2);
    } finally {
      jasmine.clock().uninstall();
    }
  });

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

describe('Environment overrides', () => {
  it('loads, grants, and revokes per-student overrides', () => {
    const getEnvironmentOverrides = jasmine.createSpy().and.returnValue(of({
      overrides: [{id: 1, examId: 5, studentId: 's1', studentName: 'Alice', studentLogin: 'alice',
                   grantedBy: 't1', grantedAt: '2026-12-24T10:00:00Z', reason: 'Host VBS', scopes: ['vm']}],
      students: [{id: 's1', fullName: 'Alice', login: 'alice', group: 'A'}]
    }));
    const grantEnvironmentOverride = jasmine.createSpy().and.returnValue(of({id: 2}));
    const revokeEnvironmentOverride = jasmine.createSpy().and.returnValue(of(undefined));
    const examApi = { getById: () => of({id: 5}), getEnvironmentOverrides, grantEnvironmentOverride, revokeEnvironmentOverride };
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const component = new MonitorComponent({} as never, examApi as never, api as never,
      {getLiveAttempts: () => of([])} as never, {detectChanges: () => {}} as never);
    component.examId = '5';
    component.loadData();
    expect(getEnvironmentOverrides).toHaveBeenCalledWith(5);
    expect(component.overrides.length).toBe(1);
    component.overrideStudentId = 's1';
    component.overrideScopes.displays = true;
    component.overrideReason = 'Lab workstation';
    component.grantOverride();
    expect(grantEnvironmentOverride).toHaveBeenCalledWith(5, 's1', ['displays'], 'Lab workstation');
    component.revokeOverride('s1');
    expect(revokeEnvironmentOverride).toHaveBeenCalledWith(5, 's1');
    component.ngOnDestroy();
  });
});

describe('Identity verification coverage status', () => {
  it('formats periodic frontal identity re-check telemetry for device status', () => {
    const now = Date.parse('2026-12-24T12:05:00Z');
    const base = {
      examId: 5, studentName: 'Alice', isFinished: false, evidenceStatus: 'Pending',
      violationCount: 0, lastSeenAt: '2026-12-24T12:04:55Z', lastAnalysisAt: '2026-12-24T12:04:55Z',
      lastAudioAt: null, score: null, pendingObservationCount: 0, confirmedObservationCount: 0,
    };
    const views = liveRoster([
      { ...base, id: 1, studentId: 's1', lastIdentityVerifiedAt: '2026-12-24T12:04:15Z', identityChecksCount: 2 },
      { ...base, id: 2, studentId: 's2', lastIdentityVerifiedAt: null, identityChecksCount: 1 },
      { ...base, id: 3, studentId: 's3', lastIdentityVerifiedAt: null, identityChecksCount: 0 },
    ], 5, now);
    expect(views[0].identityStatus).toBe('Identity verified 45s ago (2 checks)');
    expect(views[1].identityStatus).toBe('Identity check ran (1 check), no frontal match confirmed yet');
    expect(views[2].identityStatus).toBe('No periodic frontal identity re-check yet');
  });
});
