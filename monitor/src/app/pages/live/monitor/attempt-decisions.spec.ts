import { of, Subject } from 'rxjs';
import { AttemptDecisions } from './attempt-decisions';

describe('Attempt decisions', () => {
  function setup() {
    const first = new Subject<{reason: string; at: string}>();
    const pending = new Subject<object>();
    const api = {
      appeal: jasmine.createSpy().and.returnValues(first, of({reason: 'Power loss', at: 'v2'})),
      decideAppeal: jasmine.createSpy().and.returnValue(pending),
      terminate: jasmine.createSpy(),
    };
    const reload = jasmine.createSpy();
    const decisions = new AttemptDecisions(api, new Subject<void>(), () => {}, reload);
    decisions.select(1);
    decisions.showAppeal(1);
    return { decisions, api, first, pending, reload };
  }

  it('ignores a late appeal from another participant', () => {
    const { decisions, first, api } = setup();
    decisions.select(2);
    decisions.showAppeal(2);
    first.next({ reason: 'Late response', at: 'v1' });
    expect(decisions.appeal?.id).toBe(2);
    decisions.decide(1, true, 'Wrong session');
    expect(api.decideAppeal).not.toHaveBeenCalled();
  });

  it('sends one versioned decision and allows retry after failure', () => {
    const { decisions, api, pending, first, reload } = setup();
    first.next({ reason: 'Lost connection', at: 'v1' });
    decisions.decide(1, true, '  ');
    decisions.decide(1, true, ' checked ');
    decisions.decide(1, false, 'duplicate');
    expect(api.decideAppeal).toHaveBeenCalledOnceWith(1, true, 'checked', 'v1');
    pending.error(new Error('offline'));
    expect(decisions.saving).toBeFalse();
    expect(decisions.error).toBeTruthy();
    api.decideAppeal.and.returnValue(of({}));
    decisions.decide(1, true, 'checked');
    expect(reload).toHaveBeenCalledTimes(1);
    expect(decisions.appeal).toBeUndefined();
  });
});
