export interface QuestionSample {
  time: number;
  question: number;
  activity: 'context' | 'answer' | 'question' | 'scroll' | 'audio' | 'notes' | 'notesClosed' | 'inputPaused' | 'inputResumed';
  state: 'tracked' | 'drift' | 'unavailable' | 'activity';
}

export const activityLabels = {
  inputPaused: 'Input paused', inputResumed: 'Input resumed',
  context: 'Question in view', answer: 'Answer edited', question: 'Question opened',
  scroll: 'Scrolling', audio: 'Audio requested', notes: 'Scratchpad opened', notesClosed: 'Scratchpad closed',
};

export interface PaperChange {
  before: number;
  after: number;
}

export interface PaperContext extends PaperChange {
  questions: number[];
  partial: boolean;
  actions: QuestionSample[];
}

// The client refreshes the open question every five seconds. Never infer
// an earlier question from a later action or carry context across a long gap.
export const questionContextSeconds = 6;

export function matchPaperActivity(changes: PaperChange[], rows: QuestionSample[]): PaperContext[] {
  // Core returns rows ordered by session time, including delayed uploads.
  return changes.map(({before, after}) => {
    let lo = 0, hi = rows.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (rows[mid].time < before) lo = mid + 1;
      else hi = mid;
    }
    const questions: number[] = [];
    const actions: QuestionSample[] = [];
    let partial = false;
    let last = rows[lo - 1]?.time;
    if (rows[lo]?.time !== before) {
      if (last != null && rows[lo - 1].activity !== 'inputPaused' && before - last <= questionContextSeconds) questions.push(rows[lo - 1].question);
      else partial = true;
    }

    for (let i = lo; i < rows.length && rows[i].time <= after; i++) {
      const row = rows[i];
      if (last != null && row.time - last > questionContextSeconds && row.time > before) partial = true;
      if (row.activity === 'inputPaused' || row.activity === 'inputResumed') partial = true;
      if (questions[questions.length - 1] !== row.question) questions.push(row.question);
      if (row.state === 'activity' && row.activity !== 'context') actions.push(row);
      last = row.time;
    }
    if (last == null || after - last > questionContextSeconds) partial = true;
    return {before, after, questions, partial, actions};
  });
}
