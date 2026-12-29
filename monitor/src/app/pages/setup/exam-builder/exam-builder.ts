import { AnswerKeyComponent } from './answer-key';
import { examAudioLimit, prepareAudio } from './listening-audio';
import { Component, ChangeDetectorRef, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { StudentDto, StudentService } from '../../../services/student.service';
import { GroupService } from '../../../services/group.service';
import { RouterLink } from '@angular/router';
import { ExamService, QtiPreview } from '../../../services/exam.service';

import { DraftQuestion as Question, QuestionKind, interactionError, interactionKey, createQuestion, importedQuestion } from './question-types';

@Component({
  selector: 'app-exam-builder',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, AnswerKeyComponent],
  templateUrl: './exam-builder.html',
  styleUrls: ['../../../../styles/fields.css', './exam-builder.css'],
})
export class ExamBuilderComponent implements OnInit {
  qtiPreview: QtiPreview | null = null;
  importing = false;
  importError = '';
  importQti(event: Event) {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0]; input.value = '';
    this.qtiPreview = null; this.importError = '';
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { this.importError = 'The file size limit is 10 MB.'; return; }
    this.importing = true;
    this.examService.importQti(file).subscribe({
      next: preview => { this.qtiPreview = preview; this.importing = false; this.cdr.markForCheck(); },
      error: error => { this.importError = error.error?.message || 'Could not read the file.'; this.importing = false; this.cdr.markForCheck(); }
    });
  }
  applyImport() {
    if (!this.qtiPreview?.canImport) return;
    const existing = this.questions.filter(q => q.text.trim() || q.options.some(o => o.text.trim()));
    if (existing.length + this.qtiPreview.questions.length > 500) { this.importError = 'An exam can contain up to 500 questions.'; return; }
    this.questions = [...existing, ...this.qtiPreview.questions.map(importedQuestion)];
    this.qtiPreview = null;
    this.successMsg = 'Questions added to the draft. Check answers, points and scheduling before creating the exam.';
  }
  eyewearRoster?: StudentDto[];
  eyewearLoading = false;
  eyewearError = false;
  approvedStudents: StudentDto[] = [];

  loadEyewearRoster() {
    if (this.eyewearLoading || this.eyewearRoster) return;
    this.eyewearLoading = true;
    this.eyewearError = false;
    this.students.getAll().subscribe({
      next: students => {
        this.eyewearRoster = students;
        this.eyewearLoading = false;
        this.cdr.markForCheck();
      },
      error: () => {
        this.eyewearLoading = false;
        this.eyewearError = true;
        this.cdr.markForCheck();
      }
    });
  }

  approveGlasses(id: string) {
    const student = this.eyewearRoster?.find(s => s.id === id);
    if (!student || this.approvedStudents.includes(student)) return;
    this.approvedStudents.push(student);
  }

  groups: string[] = [];
  groupsError = false;
  ngOnInit() { this.groupService.getAll().subscribe({next: groups => { this.groups = groups; this.cdr.markForCheck(); }, error: () => { this.groupsError = true; this.cdr.markForCheck(); }}); }
  ifBalancedEnableLog(policy: string) {
    if (policy === 'Balanced') this.exam.recordQuestionActivity = true;
  }

  exam = {
    title: '',
    description: '',
    startTime: '',
    timeZoneId: 'Europe/Chisinau',
    durationMinutes: 60,
    lobbyMinutes: 15,
    entryWindowMinutes: 0,
    disconnectPolicy: 'Strict' as 'Strict' | 'Balanced' | 'Lenient',
    allowedGroup: '', maxAttempts: 1, passingScore: 60, recordScreen: true, estimateGaze: false, recordQuestionActivity: false, requireDeskCamera: false, allowDigitalScratchpad: false, allowSpeech: false, flagHeadMovement: true, shuffleQuestions: false, shuffleOptions: false, allowBook: false, allowLaptop: false,
  };

  questions: Question[] = [];
  saving = false;
  errorMsg = '';
  successMsg = '';

  constructor(private students: StudentService, private groupService: GroupService, private examService: ExamService, private cdr: ChangeDetectorRef) {
    this.addQuestion();
  }

  addQuestion(kind: QuestionKind = 'singleChoice') {
    this.questions.push(createQuestion(kind));
  }

  private destroyed = false;

  ngOnDestroy() {
    this.destroyed = true;
    this.questions.forEach(q => this.removeAudio(q));
  }

  removeAudio(q: Question) {
    if (q.audio) URL.revokeObjectURL(q.audio.url);
    q.audio = undefined;
    q.audioError = '';
  }

  async attachAudio(q: Question, input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = '';
    if (!file || q.audioLoading) return;
    q.audioLoading = true;
    q.audioError = '';
    try {
      const used = this.questions.reduce((sum, item) => sum + (item === q ? 0 : item.audio?.bytes ?? 0), 0);
      const audio = await prepareAudio(file, examAudioLimit - used);
      if (this.destroyed || !this.questions.includes(q)) {
        URL.revokeObjectURL(audio.url);
        return;
      }
      this.removeAudio(q);
      q.audio = audio;
    } catch (error) {
      q.audioError = error instanceof Error ? error.message : 'Could not attach audio.';
    } finally {
      q.audioLoading = false;
      if (!this.destroyed) this.cdr.markForCheck();
    }
  }

  toggleOption(q: Question, index: number) {
    const selected = new Set(q.correctIndices);
    if (selected.has(index)) selected.delete(index);
    else selected.add(index);
    q.correctIndices = [...selected].sort((a, b) => a - b);
  }

  removeQuestion(index: number) {
    if (this.questions.length > 1) {
      this.removeAudio(this.questions[index]);
      this.questions.splice(index, 1);
    }
  }

  addOption(q: Question) {
    if (q.kind !== 'trueFalse' && q.options.length < 10)
      q.options.push({ text: '' });
  }

  removeOption(q: Question, i: number) {
    if (q.kind !== 'trueFalse' && q.options.length > 2) {
      q.options.splice(i, 1);
      if (q.correctIndices) q.correctIndices = q.correctIndices.filter(n => n !== i).map(n => n > i ? n - 1 : n);
      if (i < q.correctIndex) q.correctIndex--;
      if (q.correctIndex >= q.options.length)
        q.correctIndex = q.options.length - 1;
    }
  }

  readonly questionLabels: Record<QuestionKind, string> = {
    singleChoice: 'Single choice', multipleChoice: 'Multiple choice', trueFalse: 'True / False',
    short: 'Short answer', gaps: 'Fill in the blanks', matching: 'Matching', written: 'Written response'
  };
  readonly questionKinds = Object.keys(this.questionLabels) as QuestionKind[];

  isValid(): boolean {
    const window = this.exam.entryWindowMinutes;
    if (!Number.isInteger(window) || window < 0 || window > 180) return false;
    const minutes = this.exam.lobbyMinutes;
    if (!Number.isInteger(minutes) || minutes < 0 || minutes > 60) return false;
    if (!this.exam.title.trim() || !this.exam.startTime || this.exam.durationMinutes < 1 || this.exam.durationMinutes > 480 || this.exam.maxAttempts < 1 || this.exam.maxAttempts > 10 || this.exam.passingScore < 0 || this.exam.passingScore > 100) return false;
    if (this.questions.reduce((sum, q) => sum + (q.audio?.bytes ?? 0), 0) > examAudioLimit) return false;
    return this.questions.every(q =>
      Number.isInteger(q.points) && q.points >= 1 && q.points <= 10 && !q.audioLoading && !q.audioError &&
      (q.kind !== 'multipleChoice' || (q.correctIndices?.length ?? 0) >= 2) &&
      q.text.trim() &&
      (!interactionError(q) && (q.interaction || q.kind === 'written' ? q.options.length === 0 : q.options.length >= 2 &&
      q.options.every(o => o.text.trim()) &&
      q.correctIndex < q.options.length))
    );
  }

  getTotalPoints(): number {
    return this.questions.reduce((sum, q) => sum + q.points, 0);
  }

  createExam() {
    if (!this.isValid()) {
      this.errorMsg = 'Check the schedule, required fields and answer options.';
      return;
    }

    this.saving = true;
    this.errorMsg = '';

    const payload = {
      title:           this.exam.title,
      description:     this.exam.description,
      scheduledStartLocal: this.exam.startTime || undefined,
      timeZoneId: this.exam.timeZoneId,
      durationMinutes: this.exam.durationMinutes,
      lobbyMinutes: this.exam.lobbyMinutes,
      entryWindowMinutes: this.exam.entryWindowMinutes,
      allowedGroup: this.exam.allowedGroup.trim() || undefined, maxAttempts: this.exam.maxAttempts, passingScore: this.exam.passingScore,
      recordScreen: this.exam.recordScreen,
      estimateGaze: this.exam.estimateGaze,
      glassesStudentIds: this.approvedStudents.map(s => s.id),
      disconnectPolicy: this.exam.disconnectPolicy,
      recordQuestionActivity: this.exam.recordQuestionActivity,
      requireDeskCamera: this.exam.requireDeskCamera,
      allowDigitalScratchpad: this.exam.allowDigitalScratchpad,
      allowSpeech: this.exam.allowSpeech, flagHeadMovement: this.exam.flagHeadMovement, shuffleQuestions: this.exam.shuffleQuestions, shuffleOptions: this.exam.shuffleOptions, allowedObjects: [...(this.exam.allowBook ? ["book"] : []), ...(this.exam.allowLaptop ? ["laptop"] : [])],
      questions:       this.questions.map((q, i) => ({
        text:         q.text,
        points:       q.points,
        reportCategory: q.reportCategory?.trim() || 'General',
        correctIndex: q.correctIndex,
        interaction: q.interaction ? interactionKey(q.interaction) : undefined,
        written: q.kind === 'written' || undefined,
        correctIndices: q.correctIndices,
        audioWav: q.audio?.base64,
        orderIndex:   i,
        options:      q.options.map(o => o.text),
      })),
    };

    this.examService.create(payload)
      .subscribe({
        next: () => {
          this.successMsg = 'Exam created.';
          this.saving = false; this.cdr.markForCheck();
        },
        error: (err) => {
          this.errorMsg = err.error?.message ?? 'Server error.';
          this.saving = false; this.cdr.markForCheck();
        },
      });
  }
}
