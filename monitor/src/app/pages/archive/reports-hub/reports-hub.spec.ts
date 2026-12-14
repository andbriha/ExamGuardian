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

  function setup() {
    const fixture = TestBed.createComponent(ReportsHubComponent); fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/grade-exports')).flush([]);
    http.expectOne(r => r.url.endsWith('/ExamSessions')).flush([]);
    http.expectOne(r => r.url.endsWith('/Exams')).flush([]);
    fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/Students')).flush([]);
    const component = fixture.componentInstance;
    component.openReview('1');
    http.expectOne(r => r.url.endsWith('/ExamSessions/1')).flush({id: 1, examId: 2, isFinished: true, evidenceStatus: 'Delivered', pendingObservationCount: 1, confirmedObservationCount: 0, integrityVerdict: 'UnderReview'});
    return {fixture, component};
  }
  it('blocks acceptance until all observations are dismissed and explains why', () => {
    const {fixture,component} = setup(); component.reviewNotes = 'Checked'; fixture.detectChanges();
    expect(component.reviewBlock('Accepted')).toContain('сигнали');
    component.reviewVerdict = 'Accepted'; component.saveReview(); http.expectNone(r => r.method === 'POST');
    component.review!.pendingObservationCount = 0; component.review!.evidenceStatus = 'Partial';
    expect(component.reviewBlock('Accepted')).toContain('доказів');
    expect(component.reviewBlock('Rejected')).toContain('підтвердьте');
    expect(component.reviewBlock('Inconclusive')).toBe('');
  });
  it('preserves the reason when the server rejects a stale decision', () => {
    const {component} = setup(); component.review!.pendingObservationCount = 0; component.reviewNotes = 'Recordings checked'; component.reviewVerdict = 'Accepted';
    component.saveReview(); component.saveReview();
    const request = http.expectOne(r => r.method === 'POST');
    expect(request.request.body).toEqual({verdict:'Accepted',notes:'Recordings checked'});
    request.flush({message:'Late evidence arrived'}, {status:409,statusText:'Conflict'});
    expect(component.reviewNotes).toBe('Recordings checked'); expect(component.reviewError).toBe('Late evidence arrived'); expect(component.reviewSaving).toBeFalse();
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
    http.expectOne(r => r.url.endsWith('/ExamSessions')).flush([]);
    http.expectOne(r => r.url.endsWith('/Exams')).flush([]);
    fixture.detectChanges();
    expect(sheet.group()).toBe('A'); expect(sheet.examId()).toBe(42); expect(sheet.search()).toBe('Anna');
  });

  it('cancels an older refresh and publishes only matching exam and session data', () => {
    const {component} = setup();
    component.loadReports();
    const old = http.expectOne(r => r.url.endsWith('/ExamSessions'));
    const exams = http.expectOne(r => r.url.endsWith('/Exams'));
    component.loadReports();
    expect(old.cancelled).toBeTrue();
    expect(exams.cancelled).toBeTrue();
    http.expectOne(r => r.url.endsWith('/Exams')).flush([{id: 2}]);
    expect(component.exams).toEqual([]);
    http.expectOne(r => r.url.endsWith('/ExamSessions')).flush([{id: 7, examId: 2}]);
    expect(component.sessions[0].id).toBe(7);
    expect(component.exams[0].id).toBe(2);
  });

  it('reuses grouped attempts when filters change and invalidates them on refresh', () => {
    const {fixture, component} = setup();
    const sheet: GroupResultsComponent = fixture.debugElement.query(By.directive(GroupResultsComponent)).componentInstance;
    sheet.students.set([
      {id: 'a', fullName: 'Anna', login: 'ann', group: 'A', role: 'Student'},
      {id: 'b', fullName: 'Bob', login: 'bob', group: 'A', role: 'Student'},
    ]);
    sheet.group.set('A');
    sheet.examId.set(2);
    component.loadReports();
    http.expectOne(r => r.url.endsWith('/Exams')).flush([
      {id: 2, allowedGroup: 'B'}, {id: 3, allowedGroup: 'B'}, {id: 4, allowedGroup: ''},
    ]);
    http.expectOne(r => r.url.endsWith('/ExamSessions')).flush([
      {id: 7, studentId: 'a', examId: 2, isFinished: true, integrityVerdict: 'UnderReview'},
      {id: 8, studentId: 'b', examId: 2, isFinished: true, integrityVerdict: 'Accepted'},
    ]);
    fixture.detectChanges();
    expect(sheet.availableExams().map(e => e.id)).toEqual([2, 4]);
    const rows = sheet.rows();
    expect(sheet.accepted()).toBe(1);
    expect(sheet.finished()).toBe(2);
    sheet.search.set('BOB');
    expect(sheet.visibleRows()[0].student.id).toBe('b');
    sheet.pendingOnly.set(true);
    expect(sheet.visibleRows()).toEqual([]);
    sheet.search.set('');
    expect(sheet.visibleRows()[0].student.id).toBe('a');
    expect(sheet.rows()).toBe(rows);
    component.loadReports();
    http.expectOne(r => r.url.endsWith('/ExamSessions')).flush([]);
    http.expectOne(r => r.url.endsWith('/Exams')).flush([]);
    fixture.detectChanges();
    expect(sheet.rows()).not.toBe(rows);
    expect(sheet.finished()).toBe(0);
    expect(sheet.visibleRows()).toEqual([]);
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
});
