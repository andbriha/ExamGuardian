import { of, Subject, throwError } from 'rxjs';
import { compareSessions, liveRoster, nextStep, sessionFilters } from './live-roster';
import { MonitorComponent } from './monitor';

describe('Monitor session integrity', () => {
  it('includes recording-only attempts and uses the requested time only on first selection', () => {
    const params = new Map([['session', '8'], ['stream', 'desk'], ['at', '22']]);
    const route = { snapshot: { paramMap: { get: () => '5' }, queryParamMap: params } };
    const attempts = [
      {id: 7, studentId: 'one', examId: 5, isFinished: true, pendingObservationCount: 0},
      {id: 8, studentId: 'two', examId: 5, isFinished: true, pendingObservationCount: 0, recordingChecks: {required: 2, pending: 0}},
    ];
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const page = new MonitorComponent(route as never, {getById: () => of({})} as never,
      api as never, {getLiveAttempts: () => of(attempts)} as never, {detectChanges: () => {}} as never);
    const load = spyOn(page.player, 'load');
    try {
      page.ngOnInit();
      expect(page.students.filter(sessionFilters.review).map(s => s.sessionId)).toEqual([8]);
      expect(load).toHaveBeenCalledWith(8, 'camera', 22);
      expect(page.linkedView).toBe('desk');
      page.selectSession(page.students.find(s => s.sessionId === 7)!);
      expect(load.calls.mostRecent().args[2]).toBeUndefined();
      expect(page.linkedView).toBeUndefined();
    } finally {
      page.ngOnDestroy();
    }
  });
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

describe('Teacher workflow', () => {
  const base = {
    examId: 9, studentName: 'Alex Reed', studentId: 'one', isFinished: true, evidenceStatus: 'Delivered',
    violationCount: 0, lastSeenAt: null, lastAnalysisAt: null, lastAudioAt: null, score: null,
    pendingObservationCount: 0, confirmedObservationCount: 0,
  };

  it('puts requests first and separates lost contact from a completed attempt', () => {
    const rows = liveRoster([
      {...base, id: 1, integrityVerdict: 'Accepted'},
      {...base, id: 2, status: 'PendingGrading'},
      {...base, id: 3, lateAnswerCount: 2},
      {...base, id: 4, isFinished: false},
      {...base, id: 5, isFinished: false, status: 'ResumeRequested', lastSeenAt: new Date().toISOString()},
    ], 9).sort(compareSessions);
    expect(rows.map(s => s.sessionId)).toEqual([5, 4, 3, 2, 1]);
    expect(rows.filter(sessionFilters.connection).map(s => s.sessionId)).toEqual([4]);
    expect(rows.filter(sessionFilters.decision).map(s => s.sessionId)).toEqual([3, 2]);
    expect(rows.map(nextStep)).toEqual(['Permission requested', 'No recent contact', 'Review late answers', 'Grade written work', 'Accepted']);
  });

  it('advances only within the reviewed attempt, even if another student has an open event', () => {
    const page = new MonitorComponent({} as never, {} as never, {} as never, {} as never, {} as never);
    const [session] = liveRoster([{...base, id: 5}], 9);
    page.selectedSession = session;
    const saved = {id: 1, examSessionId: 5, reviewDecision: 'NoViolation'} as const;
    const next = {id: 3, examSessionId: 5, reviewDecision: 'Pending'} as const;
    page.sessionViolations = [saved, {...next, id: 2, examSessionId: 6}, next] as never;
    spyOn(page, 'reloadAfterDecision');
    const seek = spyOn(page, 'seekToViolation');
    page.eventSaved({event: saved as never, advance: true});
    expect(seek).toHaveBeenCalledOnceWith(next as never);
    page.eventSaved({event: {...next, examSessionId: 6} as never, advance: true});
    expect(seek).toHaveBeenCalledTimes(1);
    expect(page.activeViolationMarker?.id).toBe(1);
    page.ngOnDestroy();
  });

  it('preserves an inconclusive decision and identifies acceptance with missing evidence', () => {
    const rows = liveRoster([
      {...base, id: 1, integrityVerdict: 'Inconclusive'},
      {...base, id: 2, integrityVerdict: 'Accepted', acceptedWithGap: true},
      {...base, id: 3, integrityVerdict: 'UnderReview', identityVerificationSkipped: true},
    ], 9);
    expect(rows.map(nextStep)).toEqual(['Insufficient evidence', 'Accepted (gap)', 'DEV: test attempt']);
    expect(rows.filter(sessionFilters.decision).map(s => s.sessionId)).toEqual([1, 3]);
  });

  it('keeps the open attempt when a request arrives and scopes evidence by ID, even for namesakes', () => {
    const rows = [{...base, id: 1}, {...base, id: 2}];
    const api = {getVideoChunks: () => of([]), getUnreviewed: () => of([]),
      getBySession: () => of([{id: 10, examSessionId: 1}, {id: 11, examSessionId: 2}])};
    const page = new MonitorComponent({} as never, {getById: () => of({})} as never,
      api as never, {getLiveAttempts: () => of(rows)} as never, {detectChanges: () => {}} as never);
    page.examId = '9';
    page.loadData();
    Object.assign(rows[1], {status: 'ResumeRequested', isFinished: false});
    page.reloadAfterDecision();
    expect(page.students[0].sessionId).toBe(2);
    expect(page.selectedSession?.sessionId).toBe(1);
    expect(page.sessionViolations.map(v => v.id)).toEqual([10]);
    page.filterSessions('resume');
    expect(page.selectedSession?.sessionId).toBe(2);
    expect(page.sessionViolations.map(v => v.id)).toEqual([11]);
    expect(page.nextSession).toBeUndefined();
    page.sessionSearch = '#1';
    expect(page.outsideFilter).toBeTrue();
    page.ngOnDestroy();
  });
});

describe('Manual check-in requests', () => {
  it('counts pending manual check-ins in Requests even before any session starts and submits approval', () => {
    const req = {
      id: 12,
      examId: 5,
      studentId: 's-1',
      studentName: 'Ada Lovelace',
      studentLogin: 'ada',
      studentGroup: 'CS-1',
      hasReferencePhoto: true,
      promptText: 'Show 3 fingers (code 4829).',
      verificationCode: '4829',
      failureReason: 'Face mismatch',
      studentNote: 'Glasses glare',
      submittedAtUtc: '2026-12-29T10:00:00Z',
      expiresAtUtc: '2026-12-29T10:10:00Z',
    };
    const pendingAdmissionRequests = jasmine.createSpy().and.returnValues(of([req]), of([]));
    const admissionRequestPhoto = jasmine.createSpy().and.returnValue(of(new Blob(['live'], { type: 'image/jpeg' })));
    const studentReferencePhoto = jasmine.createSpy().and.returnValue(throwError(() => ({ status: 404 })));
    const decideAdmissionRequest = jasmine.createSpy().and.returnValue(of({ id: 12, status: 'Approved' }));
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const sessions = {
      getLiveAttempts: () => of([]),
      pendingAdmissionRequests,
      admissionRequestPhoto,
      studentReferencePhoto,
      decideAdmissionRequest,
    };
    const page = new MonitorComponent({} as never, { getById: () => of({ id: 5 }) } as never,
      api as never, sessions as never, { detectChanges: () => {} } as never);
    page.examId = '5';
    page.loadData();

    expect(page.pendingAdmissions.length).toBe(1);
    expect(page.counts.resume).toBe(1);

    page.reviewAdmission(req);
    expect(admissionRequestPhoto).toHaveBeenCalledWith(12);
    expect(admissionRequestPhoto).toHaveBeenCalledWith(12, 'face');
    expect(page.admissionRefMissing).toBeFalse();
    expect(page.admissionLivePhotoUrl).toBeTruthy();

    page.admissionNotes = '   ';
    page.decideAdmission(true);
    expect(decideAdmissionRequest).not.toHaveBeenCalled();

    page.admissionNotes = 'Verified profile and gesture';
    page.decideAdmission(true);
    expect(decideAdmissionRequest).not.toHaveBeenCalled();
    page.admissionBasis = 'Profile';
    page.admissionLiveLoaded = page.admissionReferenceLoaded = true;
    page.decideAdmission(true);
    expect(decideAdmissionRequest).toHaveBeenCalledWith(12, true, 'Verified profile and gesture', 'Profile');
    expect(page.activeAdmission).toBeNull();
    expect(page.pendingAdmissions.length).toBe(0);
    expect(page.counts.resume).toBe(0);
    page.ngOnDestroy();
  });

  it('validates and applies group-wide emergency time extensions', () => {
    const extendTime = jasmine.createSpy('extendTime').and.returnValue(of({
      examId: 5,
      addedMinutes: 10,
      updatedSessions: 3,
    }));
    const getLiveAttempts = jasmine.createSpy('getLiveAttempts').and.returnValue(of([
      { id: 1, studentId: 's1', examId: 5, isFinished: false },
      { id: 2, studentId: 's2', examId: 5, isFinished: true },
    ]));
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const page = new MonitorComponent(
      {} as never,
      { getById: () => of({ id: 5 }), extendTime } as never,
      api as never,
      { getLiveAttempts } as never,
      { detectChanges: () => {} } as never,
    );
    page.examId = '5';
    page.loadData();
    expect(page.activeSessionCount).toBe(1);

    page.toggleGroupExtend();
    expect(page.showGroupExtend).toBeTrue();
    page.groupExtendMinutes = 45;
    page.groupExtendReason = 'Power flicker';
    page.applyGroupExtension();
    expect(extendTime).not.toHaveBeenCalled();
    expect(page.groupExtendError).toContain('1 and 30');

    page.groupExtendMinutes = 10;
    page.groupExtendReason = '   ';
    page.applyGroupExtension();
    expect(extendTime).not.toHaveBeenCalled();

    page.groupExtendReason = 'Campus network outage during check-in';
    page.applyGroupExtension();
    expect(extendTime).toHaveBeenCalledWith(5, 10, 'Campus network outage during check-in', jasmine.any(String));
    expect(page.showGroupExtend).toBeFalse();
    expect(page.savedMessage).toContain('+10 min');
    expect(page.savedMessage).toContain('3 active attempt(s)');
    page.ngOnDestroy();
  });

  it('updates manual check-in reference state from X-Reference-Source response header', () => {
    const req = {
      id: 19,
      examId: 5,
      studentId: 's-2',
      studentName: 'Grace Hopper',
      studentLogin: 'grace',
      studentGroup: 'CS-1',
      hasReferencePhoto: true,
      promptText: 'Show 2 fingers (code 7312).',
      verificationCode: '7312',
      submittedAtUtc: '2026-12-29T10:00:00Z',
      expiresAtUtc: '2026-12-29T10:10:00Z',
    };
    const admissionRequestPhoto = jasmine.createSpy().and.returnValue(of(new Blob(['prompt'], { type: 'image/jpeg' })));
    const admissionRequestPhotoWithSource = jasmine.createSpy().and.returnValues(
      of({ blob: new Blob(['cam'], { type: 'image/jpeg' }), source: 'camera' }),
      of({ blob: new Blob(['prof'], { type: 'image/jpeg' }), source: 'profile' }),
      of({ blob: new Blob(['ref'], { type: 'image/jpeg' }), source: 'reviewed' }),
    );
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const sessions = {
      getLiveAttempts: () => of([]),
      pendingAdmissionRequests: () => of([req]),
      admissionRequestPhoto,
      admissionRequestPhotoWithSource,
    };
    const page = new MonitorComponent({} as never, { getById: () => of({ id: 5 }) } as never,
      api as never, sessions as never, { detectChanges: () => {} } as never);
    page.examId = '5';
    page.admissionBasis = 'Profile';

    page.reviewAdmission(req);
    expect(page.admissionRefMissing).toBeTrue();
    expect(page.admissionBasis).toBe('');

    // Re-opening after profile photo is restored switches back to enrolled profile reference.
    page.reviewAdmission(req); // closes
    page.reviewAdmission({ ...req, hasReferencePhoto: false });
    expect(page.admissionRefMissing).toBeFalse();
    page.reviewAdmission(req);
    page.reviewAdmission({ ...req, openingReview: true, hasReferencePhoto: false });
    expect(page.admissionRefMissing).toBeFalse();
    expect(page.canApprove).toBeFalse();
    page.admissionLiveLoaded = page.admissionReferenceLoaded = true;
    page.admissionBasis = 'ReviewedReference';
    expect(page.canApprove).toBeTrue();
    page.ngOnDestroy();
  });

  it('triggers change detection when X-Reference-Source mismatches openingReview state', () => {
    const req = {
      id: 21,
      examId: 5,
      studentId: 's-3',
      studentName: 'Alan Turing',
      studentLogin: 'alan',
      studentGroup: 'CS-1',
      hasReferencePhoto: true,
      openingReview: false,
      promptText: 'Show 4 fingers (code 9102).',
      verificationCode: '9102',
      submittedAtUtc: '2026-12-29T10:00:00Z',
      expiresAtUtc: '2026-12-29T10:10:00Z',
    };
    const detectChanges = jasmine.createSpy('detectChanges');
    const admissionRequestPhoto = jasmine.createSpy().and.returnValue(of(new Blob(['prompt'], { type: 'image/jpeg' })));
    const admissionRequestPhotoWithSource = jasmine.createSpy().and.returnValue(
      of({ blob: new Blob(['ref'], { type: 'image/jpeg' }), source: 'reviewed' }),
    );
    const api = { getVideoChunks: () => of([]), getBySession: () => of([]), getUnreviewed: () => of([]) };
    const sessions = {
      getLiveAttempts: () => of([]),
      pendingAdmissionRequests: () => of([req]),
      admissionRequestPhoto,
      admissionRequestPhotoWithSource,
    };
    const page = new MonitorComponent({} as never, { getById: () => of({ id: 5 }) } as never,
      api as never, sessions as never, { detectChanges } as never);
    page.examId = '5';

    detectChanges.calls.reset();
    page.reviewAdmission(req);
    expect(page.admissionError).toContain('The review changed');
    expect(detectChanges).toHaveBeenCalled();
    page.ngOnDestroy();
  });
});
