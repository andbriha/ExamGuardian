export type QuestionKind = 'singleChoice' | 'trueFalse' | 'multipleChoice' | 'written' | InteractionKind;
type InteractionKind = 'short' | 'gaps' | 'matching';
interface KeyRow { prompt: string; solution: string }
interface DraftInteraction { kind: InteractionKind; rows: KeyRow[] }
export function interactionKey(task: DraftInteraction) {
  return {kind: task.kind, rows: task.rows.map(row => ({
    prompt: row.prompt.trim(),
    accepted: (task.kind === 'matching' ? [row.solution] : row.solution.split('|')).map(s => s.trim())
  }))};
}

export function interactionError(q: DraftQuestion): string {
  if (!q.interaction) return '';
  const {kind, rows} = interactionKey(q.interaction);
  if (kind === 'gaps' && q.text.split('___').length !== rows.length + 1)
    return 'Use one ___ marker in the question for each blank below.';
  if (rows.some(r => r.accepted.length > 8 || r.accepted.some(a => !a || a.length > 160)))
    return 'Enter 1 to 8 accepted answers per field, up to 160 characters each.';
  if (kind === 'matching') {
    const distinct = (values: string[]) => new Set(values.map(v => v.normalize().replace(/\s+/g, ' '))).size === rows.length;
    if (rows.some(r => !r.prompt) || !distinct(rows.map(r => r.prompt)) || !distinct(rows.map(r => r.accepted[0])))
      return 'Each side needs distinct, non-empty entries.';
  }
  return '';
}
export interface DraftQuestion {
  kind?: QuestionKind;
  interaction?: DraftInteraction;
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
  const interaction = kind === 'short' || kind === 'matching' || kind === 'gaps'
    ? {kind, rows: Array.from({length: kind === 'matching' ? 2 : 1}, () => ({prompt: '', solution: ''}))}
    : undefined;
  return {kind, interaction, ...(kind === 'multipleChoice' ? {correctIndices: []} : {}), reportCategory:'Тестові завдання', text:'', points:1, correctIndex:0,
    options: (interaction || kind === 'written' ? [] : kind === 'trueFalse' ? ['Правда', 'Неправда'] : ['', '', '', '']).map(text => ({text}))};
}
export function importedQuestion(question: {text:string; points:number; correctIndex:number; options:string[]}): DraftQuestion {
  const labels = question.options.map(option => option.trim().toLowerCase());
  const trueFalse = labels.length === 2 && [['true','false'],['правда','неправда'],['так','ні']].some(pair => pair.every(label => labels.includes(label)));
  return {...question,reportCategory:'Тестові завдання',kind:trueFalse ? 'trueFalse' : 'singleChoice',options:question.options.map(text => ({text}))};
}
