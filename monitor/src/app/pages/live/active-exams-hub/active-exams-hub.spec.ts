import { provideZonelessChangeDetection } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ActiveExamsHubComponent } from './active-exams-hub';

describe('ActiveExamsHubComponent', () => {
  let component: ActiveExamsHubComponent;
  let fixture: ComponentFixture<ActiveExamsHubComponent>;
  let http: HttpTestingController;
  const summary = () => http.expectOne(r => r.method === 'GET' && r.url.endsWith('/Exams/active-summary'));

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
      imports: [ActiveExamsHubComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(ActiveExamsHubComponent);
    component = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    jasmine.clock().install();
    fixture.detectChanges();
  });

  afterEach(() => {
    fixture.destroy();
    jasmine.clock().uninstall();
    http.verify();
  });

  it('uses one summary request and never overlaps slow refreshes', () => {
    const first = summary();
    jasmine.clock().tick(10000);
    http.expectNone(() => true);
    first.flush([{id: 8, title: 'Math', allowedGroup: 'A', durationMinutes: 60,
                  activeAttempts: 3, totalAttempts: 5}]);
    expect(component.activeExams[0]).toEqual(jasmine.objectContaining({
      id: '8', groupName: 'A', activeStudents: 3, totalStudents: 5
    }));
    jasmine.clock().tick(10000);
    const next = summary();
    fixture.destroy();
    expect(next.cancelled).toBeTrue();
  });

  it('recovers on the next poll after an API error', () => {
    summary().flush({}, {status: 503, statusText: 'Unavailable'});
    expect(component.errorMessage).toBeTruthy();
    jasmine.clock().tick(10000);
    summary().flush([]);
    expect(component.errorMessage).toBe('');
    expect(component.isLoading).toBeFalse();
  });
});
