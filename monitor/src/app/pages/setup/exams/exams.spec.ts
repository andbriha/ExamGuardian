import { ChangeDetectorRef } from '@angular/core';
import { ExamService } from '../../../services/exam.service';
import { ExamsComponent, ExamSummary } from './exams';

describe('Exam list', () => {
  let page: ExamsComponent;

  beforeEach(() => {
    page = new ExamsComponent(
      jasmine.createSpyObj<ExamService>('ExamService', ['getAll']),
      jasmine.createSpyObj<ChangeDetectorRef>('ChangeDetectorRef', ['markForCheck']),
    );
    const exam: ExamSummary = {
      id: 12,
      title: 'English',
      status: 'active',
      description: '',
      startTime: new Date().toISOString(),
      durationMinutes: 45,
      questionsCount: 15,
    };
    page.exams = [exam, { ...exam, id: 120, title: 'English II', status: 'completed' }];
  });

  it('combines status and title without changing the full counts', () => {
    page.query = ' ENGLISH ';
    page.filter = 'completed';
    expect(page.visibleExams.map((e) => e.id)).toEqual([120]);
    expect(page.count('all')).toBe(2);
    expect(page.count('active')).toBe(1);
  });

  it('keeps a flexible exam active while personal deadlines are still running', () => {
    const now = Date.now();
    page.exams = [{
      ...page.exams[0],
      startTime: new Date(now - 70 * 60000).toISOString(),
      scheduledEndTime: new Date(now - 60000).toISOString(),
      activeDeadlineUtc: new Date(now + 60000).toISOString(),
    }];
    page.updateStatuses();
    expect(page.exams[0].status).toBe('active');
    page.exams[0].activeDeadlineUtc = undefined;
    page.updateStatuses();
    expect(page.exams[0].status).toBe('completed');
  });

  it('matches an exact ID with or without a hash', () => {
    for (const query of ['12', '#12']) {
      page.query = query;
      expect(page.visibleExams.map((e) => e.id)).toEqual([12]);
    }
  });

  it('moves a scheduled exam into the active filter on the server clock tick', () => {
    page.exams = [{ ...page.exams[0], status: 'upcoming' }];
    page.filter = 'active';
    expect(page.visibleExams).toEqual([]);
    expect(page.updateStatuses()).toBeTrue();
    expect(page.visibleExams.length).toBe(1);
    expect(page.updateStatuses()).toBeFalse();
  });

  it('duplicates an exam and navigates to edit the fresh copy', () => {
    const duplicate = jasmine.createSpy('duplicate').and.returnValue({
      subscribe: (obs: { next: (v: unknown) => void }) => {
        obs.next({ id: 305, title: 'English (Copy)', durationMinutes: 45 });
        return { unsubscribe() {} };
      }
    });
    const navigate = jasmine.createSpy('navigate').and.returnValue(Promise.resolve(true));
    const pageWithRouter = new ExamsComponent(
      { duplicate } as never,
      jasmine.createSpyObj<ChangeDetectorRef>('ChangeDetectorRef', ['markForCheck']),
      { navigate } as never,
    );
    pageWithRouter.duplicateExam(page.exams[0]);
    expect(duplicate).toHaveBeenCalledWith(12);
    expect(navigate).toHaveBeenCalledWith(['/edit-exam', 305]);
  });
});
