import { matchPaperActivity, QuestionSample } from './paper-activity';

describe('Paper activity', () => {
  const change = {before: 42, after: 45};
  const event = (time: number, question: number, activity: QuestionSample['activity'] = 'context'): QuestionSample =>
    ({time, question, activity, state: 'activity'});

  it('joins the open question with actions inside the interval only', () => {
    const answer = event(43, 2, 'answer');
    const [result] = matchPaperActivity([change], [event(40, 2), answer, event(46, 2, 'audio')]);
    expect(result).toEqual({...change, questions: [2], actions: [answer], partial: false});
  });

  it('preserves transitions including a return to the first question', () => {
    const [result] = matchPaperActivity([change], [event(40, 2), event(43, 3, 'question'), event(45, 2, 'question')]);
    expect(result.questions).toEqual([2, 3, 2]);
    expect(result.actions.length).toBe(2);
  });

  it('does not carry stale context forward or infer a question from later events', () => {
    const [result] = matchPaperActivity([change], [event(30, 1), event(46, 4)]);
    expect(result.questions).toEqual([]);
    expect(result.partial).toBeTrue();
    expect(matchPaperActivity([change], [event(44, 5, 'notes')])[0].partial).toBeTrue();
  });

  it('prefers the exact start and does not treat gaze samples as actions', () => {
    const [result] = matchPaperActivity([change], [
      event(41, 1), event(42, 3), {...event(43, 3, 'audio'), state: 'tracked'}
    ]);
    expect(result).toEqual({...change, questions: [3], actions: [], partial: false});
  });
});
