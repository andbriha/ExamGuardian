import { of, Subject, throwError } from 'rxjs';
import { AlertQueue } from './alert-queue';

describe('Alert queue', () => {
  const roster = [{ sessionId: 1, name: 'Anna' }, { sessionId: 2, name: 'Bob' }];
  const observations = [
    { id: 1, examSessionId: 1, violationType: 'book', reviewDecision: 'Pending' },
    { id: 2, examSessionId: 2, violationType: 'voice', reviewDecision: 'InsufficientEvidence' },
  ];

  function setup() {
    const getUnreviewed = jasmine.createSpy();
    const queue = new AlertQueue({getUnreviewed}, type => type, new Subject<void>(), () => {});
    queue.setRoster(roster);
    return {getUnreviewed, queue};
  }

  it('finds an exact attempt number and keeps camera placement under device checks', () => {
    const {getUnreviewed, queue} = setup();
    getUnreviewed.and.returnValue(of([...observations, {id: 3, examSessionId: 2, violationType: 'camera_off_center'}]));
    queue.refresh();
    queue.search.set('#2');
    expect(queue.visible()).toEqual([]);
    queue.filter.set('device');
    expect(queue.visible().map(a => a.id)).toEqual(['3']);
  });

  it('keeps the last queue on failure and separates waiting observations', () => {
    const {getUnreviewed, queue} = setup();
    getUnreviewed.and.returnValues(of(observations), throwError(() => new Error('offline')), of([]));
    queue.refresh();
    queue.refresh();
    expect(queue.error).toBeTruthy();
    expect(queue.visible().map(a => a.id)).toEqual(['1']);
    queue.filter.set('waiting');
    expect(queue.visible().map(a => a.id)).toEqual(['2']);
    queue.filter.set('all');
    queue.search.set('  ANNA ');
    expect(queue.visible().map(a => a.id)).toEqual(['1']);
    queue.refresh();
    expect(queue.error).toBe('');
    expect(queue.alerts()).toEqual([]);
  });

  it('keeps technical checks accessible without presenting them as new conduct observations', () => {
    const {getUnreviewed, queue} = setup();
    getUnreviewed.and.returnValue(of([...observations, {...observations[0], id: 4, violationType: 'virtual_machine'}]));
    queue.refresh();
    expect(queue.deviceCount()).toBe(1);
    expect(queue.visible().map(a => a.id)).toEqual(['1']);
    queue.filter.set('device');
    expect(queue.visible().map(a => a.id)).toEqual(['4']);
    queue.filter.set('all');
    expect(queue.visible().length).toBe(3);
  });

  it('shares a pending refresh and checks the current roster when it returns', () => {
    const {getUnreviewed, queue} = setup();
    const pending = new Subject<typeof observations>();
    getUnreviewed.and.returnValue(pending);
    queue.refresh();
    queue.setRoster([roster[1]]);
    queue.refresh();
    expect(getUnreviewed).toHaveBeenCalledTimes(1);
    pending.next(observations);
    expect(queue.alerts().map(a => a.studentName)).toEqual(['Bob']);
    queue.setRoster([]);
    expect(queue.alerts()).toEqual([]);
  });

  it('passes examId to getUnreviewed when set', () => {
    const {getUnreviewed, queue} = setup();
    getUnreviewed.and.returnValue(of([observations[0]]));
    queue.setExamId(42);
    queue.refresh();
    expect(getUnreviewed).toHaveBeenCalledWith(42);
  });
});
