import { provideZonelessChangeDetection } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { TestBed } from '@angular/core/testing';
import { ReportsHubComponent } from './reports-hub';
import { By } from '@angular/platform-browser';
import { GroupResultsComponent } from '../group-results/group-results';
import { ExamSessionDto } from '../../../services/session.service';

describe('Teacher review workflow', () => {
  let http: HttpTestingController;
  beforeEach(async () => {
    await TestBed.configureTestingModule({imports: [ReportsHubComponent], providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])]}).compileComponents();
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());
  it('shows the server contact gap separately from the examiner decision', () => {
    const {fixture, component} = setup();
    component.reviewHistory = [{
      verdict: 'Resumed', at: '2026-01-01T10:02:03Z', lastSeenAt: '2026-01-01T10:00:00Z',
      approvedInterruption: true, lastCameraAt: '2026-01-01T09:59:58Z'
    }];
    fixture.detectChanges();
    const history = fixture.nativeElement.querySelector('details').textContent;
    expect(history).toContain('2 min 3 s');
    expect(history).toContain('Continuation authorized');
    expect(history).toContain('Last camera analysis');
  });

  it('requires a valid mark before sending written grades with the review version', () => {
    const {component} = setup();
    component.openReview('1');
    http.expectOne(r => r.url.endsWith('/ExamSessions/1')).flush({
      id: 1, status: 'PendingGrading', isFinished: true, reviewVersion: 'version'
    });
    http.expectOne(r => r.url.endsWith('/1/written')).flush([
      {id: 3, prompt: 'Explain', answer: 'Because', maximum: 3}
    ]);
    expect(component.reviewBlock('Accepted')).toContain('Grade written');
    for (const mark of [undefined, -1, 1.5, 4]) {
      component.responses[0].mark = mark;
      component.gradeWritten();
      http.expectNone(r => r.method === 'POST');
    }
    component.responses[0].mark = 0;
    component.gradeWritten();
    const req = http.expectOne(r => r.url.endsWith('/1/written') && r.method === 'POST');
    expect(req.request.body).toEqual({awards: {3: 0}, expectedVersion: 'version'});
    req.flush({}, {status: 409, statusText: 'Conflict'});
    expect(component.reviewSaving).toBeFalse();
    expect(component.reviewError).toContain('Refresh');
  });

  const catalog = {groups: ['A'], exams: [{id: 42, title: 'Exam'}], history: []};
  const pageData = {
    students: [{id: 'a', fullName: 'Anna', login: 'ann', group: 'A', role: 'Student'}],
    sessions: [], total: 51, matched: 51, accepted: 12, finished: 17
  };

  function setup() {
    const fixture = TestBed.createComponent(ReportsHubComponent); fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/grade-exports')).flush([]);
    http.expectOne(r => r.url.endsWith('/report-archive/catalog')).flush(catalog);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.openReview('1');
    http.expectOne(r => r.url.endsWith('/ExamSessions/1')).flush({id: 1, examId: 2, isFinished: true, evidenceStatus: 'Delivered', pendingObservationCount: 1, confirmedObservationCount: 0, integrityVerdict: 'UnderReview'});
    return {fixture, component};
  }
  it('blocks acceptance until all observations are dismissed and explains why', () => {
    const {fixture,component} = setup(); component.reviewNotes = 'Checked'; fixture.detectChanges();
    expect(component.reviewBlock('Accepted')).toContain('signals');
    component.reviewVerdict = 'Accepted'; component.saveReview(); http.expectNone(r => r.method === 'POST');
    component.review!.pendingObservationCount = 0; component.review!.evidenceStatus = 'Partial';
    expect(component.reviewBlock('Accepted')).toContain('evidence');
    expect(component.reviewBlock('Rejected')).toContain('confirm');
    expect(component.reviewBlock('Inconclusive')).toBe('');
  });
  it('allows acceptance when only contextual observations remain pending unless confirmed', () => {
    const {component} = setup();
    component.review!.pendingObservationCount = 3;
    component.review!.blockingPendingObservationCount = 0;
    component.review!.confirmedObservationCount = 0;
    expect(component.reviewBlock('Accepted')).toBe('');
    component.review!.confirmedObservationCount = 1;
    expect(component.reviewBlock('Accepted')).toContain('signals');
    component.review!.confirmedObservationCount = 0;
    component.review!.blockingPendingObservationCount = 1;
    expect(component.reviewBlock('Accepted')).toContain('signals');
  });
  it('preserves the reason when the server rejects a stale decision', () => {
    const {component} = setup(); component.review!.pendingObservationCount = 0; component.reviewNotes = 'Recordings checked'; component.reviewVerdict = 'Accepted';
    component.saveReview(); component.saveReview();
    const request = http.expectOne(r => r.method === 'POST');
    expect(request.request.body).toEqual({verdict:'Accepted',notes:'Recordings checked'});
    request.flush({message:'Late evidence arrived'}, {status:409,statusText:'Conflict'});
    expect(component.reviewNotes).toBe('Recordings checked'); expect(component.reviewError).toBe('Late evidence arrived'); expect(component.reviewSaving).toBeFalse();
  });
  it('lets teachers confirm a recording check before choosing acceptance again', () => {
    const {fixture, component} = setup();
    component.review!.pendingObservationCount = 0;
    component.reviewVerdict = 'Accepted';
    component.reviewNotes = 'Recordings reviewed';
    component.saveReview();
    http.expectOne(r => r.method === 'POST').flush(
      {code: 'check_recording'}, {status: 409, statusText: 'Recording check required'}
    );
    component.reviewVerdict = 'Inconclusive';
    fixture.detectChanges();
    expect(component.reviewBlock('Accepted')).toContain('recording');
    fixture.nativeElement.querySelector('.decision input[type=checkbox]').click();
    expect(component.reviewBlock('Accepted')).toBe('');
  });

  it('preserves a zero mark when the examiner cancels a refresh', () => {
    const {component, fixture} = setup();
    component.responses = [{id: 3, prompt: 'Explain', answer: '', maximum: 5, mark: 0}];
    component.refreshReview();
    fixture.detectChanges();
    fixture.nativeElement.querySelector('dialog button.secondary').click();
    expect(component.gradedCount).toBe(1);
    http.expectNone(r => r.url.endsWith('/ExamSessions/1'));
  });

  it('offers an actionable decision for DEV without allowing acceptance', () => {
    const {component} = setup();
    component.openReview('2');
    http.expectOne(r => r.url.endsWith('/ExamSessions/2')).flush({id:2, isFinished:true, identityVerificationSkipped:true, evidenceStatus:'Delivered', pendingObservationCount:0, confirmedObservationCount:0});
    expect(component.reviewVerdict).toBe('');
    expect(component.reviewBlock('Accepted')).toContain('DEV');
    expect(component.reviewBlock('Inconclusive')).toBe('');
  });
  it('keeps the group, exam and search while refreshing the archive', () => {
    const {fixture, component} = setup();
    const sheet = fixture.debugElement.query(By.directive(GroupResultsComponent)).componentInstance as GroupResultsComponent;
    sheet.group.set('A'); sheet.examId.set(42); sheet.search.set('Anna');
    component.loadReports(); fixture.detectChanges();
    expect(fixture.debugElement.query(By.directive(GroupResultsComponent)).componentInstance).toBe(sheet);
    http.expectOne(r => r.url.endsWith('/report-archive/catalog')).flush(catalog);
    fixture.detectChanges();
    expect(sheet.group()).toBe('A');
    expect(sheet.examId()).toBe(42);
    expect(sheet.search()).toBe('Anna');
    fixture.destroy();
  });

  it('cancels obsolete pages and keeps counts for the whole group', () => {
    const {fixture} = setup();
    const sheet: GroupResultsComponent = fixture.debugElement.query(By.directive(GroupResultsComponent)).componentInstance;
    sheet.group.set('A');
    sheet.examId.set(42);
    fixture.detectChanges();
    const old = http.expectOne(r => r.url.endsWith('/report-archive'));
    expect(old.request.params.get('pageSize')).toBe('50');
    sheet.pendingOnly.set(true);
    fixture.detectChanges();
    expect(old.cancelled).toBeTrue();
    http.expectOne(r => r.params.get('pendingOnly') === 'true').flush(pageData);
    fixture.detectChanges();
    expect(sheet.result()?.finished).toBe(17);
    fixture.nativeElement.querySelector('button[aria-label="Next"]').click();
    fixture.detectChanges();
    http.expectOne(r => r.params.get('page') === '2').flush(pageData);
    expect(sheet.result()?.rows[0].student.login).toBe('ann');
  });

  it('exports the entire group even when the visible table is filtered', () => {
    const {fixture} = setup();
    const sheet: GroupResultsComponent = fixture.debugElement.query(By.directive(GroupResultsComponent)).componentInstance;
    sheet.group.set('A');
    sheet.examId.set(42);
    sheet.pendingOnly.set(true);
    fixture.detectChanges();
    http.expectOne(r => r.params.get('pendingOnly') === 'true').flush(pageData);
    spyOn(HTMLAnchorElement.prototype, 'click');
    const blob = spyOn(URL, 'createObjectURL').and.returnValue('blob:test');
    sheet.download();
    const first = http.expectOne(r => r.params.get('pageSize') === '100');
    expect(first.request.params.get('pendingOnly')).toBe('false');
    first.flush({...pageData, total: 101});
    expect(blob).not.toHaveBeenCalled();
    http.expectOne(r => r.params.get('page') === '2').flush({...pageData, total: 101});
    expect(blob).toHaveBeenCalledTimes(1);
  });

  it('prints only a finished attempt and escapes the names in the report', () => {
    const {component} = setup();
    const write = jasmine.createSpy('write');
    const popup = spyOn(window, 'open').and.returnValue({document: {write, close: () => {}}} as unknown as Window);
    const attempt = {id: 19, examTitle: 'A & B', studentName: '<Anna>', isFinished: false} as ExamSessionDto;
    component.downloadReport(attempt);
    expect(popup).not.toHaveBeenCalled();
    component.downloadReport({...attempt, isFinished: true});
    const html = write.calls.mostRecent().args[0];
    expect(html).toContain('#OPS-19');
    expect(html).toContain('A &amp; B');
    expect(html).toContain('&lt;Anna&gt;');
  });

  it('allows accepting partial evidence only after confirming documented recording gap', () => {
    const {fixture, component} = setup();
    component.review!.pendingObservationCount = 0;
    component.review!.evidenceStatus = 'Partial';
    component.review!.reviewVersion = 'v1';
    component.reviewVerdict = 'Accepted';
    component.reviewNotes = 'Power outage interrupted last clip';
    component.reviewHistory = [{verdict: 'InterruptionUnresolved', at: '2026-01-01T10:00:00Z', notes: 'Reached deadline'}];
    fixture.detectChanges();
    expect(component.hasUnresolvedInterruption).toBeTrue();
    expect(component.reviewBlock('Accepted')).toContain('incomplete');
    component.acceptIncompleteEvidence = true;
    expect(component.reviewBlock('Accepted')).toBe('');
    component.saveReview();
    const req = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/ExamSessions/1/review'));
    expect(req.request.body).toEqual({
      verdict: 'Accepted',
      notes: 'Power outage interrupted last clip',
      acceptIncompleteEvidence: true,
      expectedVersion: 'v1'
    });
    req.flush({id: 1, integrityVerdict: 'Accepted', acceptedWithGap: true});
    http.expectOne(r => r.url.endsWith('/report-archive/catalog')).flush(catalog);
    http.expectOne(r => r.url.endsWith('/grade-exports')).flush([]);
    expect(component.reviewSuccess).toBe('Decision saved.');
  });
});
