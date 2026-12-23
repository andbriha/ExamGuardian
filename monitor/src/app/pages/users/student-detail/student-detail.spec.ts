import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { StudentDetailComponent } from './student-detail';

describe('Student detail', () => {
  it('loads its actual route id and requests the protected photo', async () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(),provideHttpClient(),provideHttpClientTesting(),provideRouter([{path:'student/:id',component:StudentDetailComponent}])]});
    const harness = await RouterTestingHarness.create('/student/test-student');
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/Students/test-student').flush({id:'test-student',fullName:'Test Participant',login:'participant',group:'Test',role:'Student'});
    http.expectOne('/api/Students/test-student/photo').flush(new Blob(['test'],{type:'image/jpeg'}));
    harness.detectChanges();
    expect(harness.routeNativeElement?.textContent).toContain('Test Participant');
    http.verify();
  });

  it('removes the reference photo and anonymizes a student profile via GDPR endpoints', async () => {
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(),provideHttpClient(),provideHttpClientTesting(),provideRouter([{path:'student/:id',component:StudentDetailComponent}])]});
    const harness = await RouterTestingHarness.create('/student/s-1');
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/Students/s-1').flush({id:'s-1',fullName:'Ada Lovelace',login:'ada',group:'CS',role:'Student'});
    http.expectOne('/api/Students/s-1/photo').flush(new Blob(['jpg'],{type:'image/jpeg'}));
    harness.detectChanges();

    const component = harness.routeDebugElement?.componentInstance as StudentDetailComponent;
    component.removePhoto();
    const deletePhotoReq = http.expectOne('/api/Students/s-1/photo');
    expect(deletePhotoReq.request.method).toBe('DELETE');
    deletePhotoReq.flush(null);
    expect(component.photoUrl).toBe('');

    component.confirmAnonymize = true;
    component.anonymizeReason = 'Art. 17 request';
    component.anonymizeStudent();
    const anonReq = http.expectOne('/api/Students/s-1/anonymize');
    expect(anonReq.request.method).toBe('POST');
    expect(anonReq.request.body).toEqual({ reason: 'Art. 17 request' });
    anonReq.flush({ studentId: 's-1', anonymizedAtUtc: '2026-12-24T12:00:00Z', purgedSessionCount: 2 });
    harness.detectChanges();
    expect(component.student?.anonymizedAt).toBe('2026-12-24T12:00:00Z');
    expect(harness.routeNativeElement?.textContent).toContain('Anonymized');
    http.verify();
  });
});
