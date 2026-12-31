import { StudentDto } from '../../../services/student.service';
import { ExamSessionDto } from '../../../services/session.service';

export interface GroupResultRow { student: StudentDto; latest?: ExamSessionDto; attempts: ExamSessionDto[]; }

export function groupResults(students: StudentDto[], sessions: ExamSessionDto[], group: string, examId: number): GroupResultRow[] {
  const roster = students.filter(student => (student.group || '') === group);
  const attemptsByStudent = new Map<string, ExamSessionDto[]>();
  for (const student of roster) attemptsByStudent.set(student.id, []);
  for (const session of sessions) {
    if (session.examId === examId) attemptsByStudent.get(session.studentId)?.push(session);
  }

  roster.sort((a, b) => a.fullName.localeCompare(b.fullName, 'en'));
  return roster.map(student => {
    const attempts = attemptsByStudent.get(student.id)!;
    attempts.sort((a, b) => Date.parse(b.startTime) - Date.parse(a.startTime) || b.id - a.id);
    return { student, latest: attempts[0], attempts };
  });
}

export function resultVerdict(session?: Pick<ExamSessionDto,
  'isFinished' | 'integrityVerdict' | 'identityVerificationSkipped' | 'acceptedWithGap' | 'evidenceStatus'>): string {
  if (!session) return 'Not started';
  if (!session.isFinished) return 'In progress';
  if (session.integrityVerdict === 'Retake') return 'Failed · access closed';
  if (session.identityVerificationSkipped) return 'DEV: test attempt';
  if (session.integrityVerdict === 'Accepted' && (session.acceptedWithGap || (session.evidenceStatus && !['Delivered', 'Expired', 'NotRequired'].includes(session.evidenceStatus))))
    return 'Accepted (gap)';
  return ({Accepted: 'Accepted', Rejected: 'Rejected', Inconclusive: 'Insufficient evidence'} as Record<string, string>)[session.integrityVerdict] || 'Awaiting decision';
}
