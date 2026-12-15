export type QuestionKind = 'singleChoice' | 'trueFalse' | 'multipleChoice' | 'written';
export interface DraftQuestion {
  kind?: QuestionKind;
  correctIndices?: number[];
  audio?: {name: string; url: string; base64: string; bytes: number};
  audioLoading?: boolean;
  audioError?: string;
  text: string;
  points: number;
  reportCategory?: string;
  correctIndex: number;
  options: { text: string }[];
}
export function createQuestion(kind: QuestionKind = 'singleChoice'): DraftQuestion {
  return {kind, ...(kind === 'multipleChoice' ? {correctIndices: []} : {}), reportCategory:'Тестові завдання', text:'', points:1, correctIndex:0,
    options: (kind === 'written' ? [] : kind === 'trueFalse' ? ['Правда', 'Неправда'] : ['', '', '', '']).map(text => ({text}))};
}
export function importedQuestion(question: {text:string; points:number; correctIndex:number; options:string[]}): DraftQuestion {
  const labels = question.options.map(option => option.trim().toLowerCase());
  const trueFalse = labels.length === 2 && [['true','false'],['правда','неправда'],['так','ні']].some(pair => pair.every(label => labels.includes(label)));
  return {...question,reportCategory:'Тестові завдання',kind:trueFalse ? 'trueFalse' : 'singleChoice',options:question.options.map(text => ({text}))};
}
