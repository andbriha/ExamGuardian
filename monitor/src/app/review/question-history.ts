import { QuestionSample, questionContextSeconds } from '../services/paper-activity';

export type Action = Pick<QuestionSample, 'time' | 'question' | 'activity'>;

export interface Question {
  id: number;
  number: number;
  prompt: string | null;
  options?: string[];
  saved: boolean;
  savedAt: number | null;
  finalAnswer?: string[] | null;
}

export interface LateAnswer {
  questionId: number;
  original: string[] | null;
  proposed: string[];
  editTime: number;
  deadlineUtc: string;
  receivedAt: string;
  accepted: boolean | null;
  reviewer?: string;
  reviewedAt?: string;
  reason?: string;
}

export interface Journal {
  lateAnswers?: LateAnswer[];
  sessionId: number;
  enabled: boolean;
  isFinished: boolean;
  questions: Question[];
  events: Action[];
}

export interface Interval {
  start: number;
  end: number;
  gapBefore: boolean;
  returned: boolean;
  actions: Action[];
}

export interface QuestionHistory extends Question {
  intervals: Interval[];
  returns: number;
  coveredSeconds: number;
}

// Times describe the open question only. A gap breaks the span, even if the
// question number is unchanged. Only a different question can prove a return.
export function questionHistory(journal: Journal): QuestionHistory[] {
  const questions = journal.questions.map<QuestionHistory>(q => ({...q, intervals: [], returns: 0, coveredSeconds: 0}));
  const byNumber = new Map(questions.map(q => [q.number, q]));
  let previous: Action | undefined;
  for (const event of journal.events) {
    const question = byNumber.get(event.question);
    if (!question) continue;
    const gapBefore = previous?.activity === 'inputPaused' || event.activity === 'inputResumed'
      || event.time - (previous?.time ?? 0) > questionContextSeconds;
    let interval = question.intervals.at(-1);
    if (!interval || previous?.question !== event.question || gapBefore) {
      const returned = !!interval && previous?.question !== event.question;
      if (returned) question.returns++;
      interval = {start: event.time, end: event.time, returned, gapBefore, actions: []};
      question.intervals.push(interval);
    }
    question.coveredSeconds += event.time - interval.end;
    interval.end = event.time;
    if (event.activity !== 'context' && event.activity !== 'question') interval.actions.push(event);
    previous = event;
  }
  return questions;
}
