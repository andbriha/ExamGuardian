import { preset } from '../../../services/proctoring';
import { ProctoringSettings } from './proctoring-settings';
import { AnswerKeyComponent } from './answer-key';
import { examAudioLimit, prepareAudio } from './listening-audio';
import { Component, ChangeDetectorRef, OnInit, Optional } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { StudentDto, StudentService } from '../../../services/student.service';
import { GroupService } from '../../../services/group.service';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ExamAuthoringDto, ExamService, QtiPreview } from '../../../services/exam.service';

import { DraftQuestion as Question, QuestionKind, interactionError, interactionKey, createQuestion, importedQuestion, authoringQuestion } from './question-types';

@Component({
  selector: 'app-exam-builder',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, AnswerKeyComponent, ProctoringSettings],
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
  missingGlassesCount = 0;
  approvedStudents: StudentDto[] = [];
  private loadedEyewearRoster?: StudentDto[];
  private unresolvedGlassesIds: string[] = [];
  private rosterGeneration = 0;
  private authoringGeneration = 0;

  changeParticipantGroup() {
    this.rosterGeneration++;
    this.eyewearError = this.eyewearLoading = false;
    this.approvedStudents = [];
    this.unresolvedGlassesIds = [];
    this.missingGlassesCount = 0;
    this.loadedEyewearRoster = this.eyewearRoster;
    this.checkGroupPhotos();
  }

  checkGroupPhotos() {
    if (this.exam.allowedGroup && this.exam.proctoring.checkIn === 'VerifiedProfile' && !this.eyewearError)
      this.loadEyewearRoster();
  }

  dismissMissingGlasses() {
    if (this.eyewearLoading || !this.loadedEyewearRoster || !this.missingGlassesCount) return;
    this.eyewearRoster = this.loadedEyewearRoster;
    this.unresolvedGlassesIds = [];
    this.missingGlassesCount = 0;
    this.eyewearError = false;
    this.cdr.markForCheck();
  }

  loadEyewearRoster() {
    if (this.eyewearLoading || this.eyewearRoster) return;
    const generation = ++this.rosterGeneration;
    this.eyewearLoading = true;
    this.loadedEyewearRoster = undefined;
    this.missingGlassesCount = 0;
    this.eyewearError = false;
    this.students.getAll().subscribe({
      next: roster => {
        if (generation !== this.rosterGeneration) return;
        const students = roster.filter(student => !student.anonymizedAt && student.isActive !== false);
        this.loadedEyewearRoster = students;
        const ids = new Set(this.unresolvedGlassesIds);
        const approved = students.filter(student => ids.has(student.id) && this.inParticipantGroup(student));
        this.approvedStudents = approved;
        if (approved.length !== ids.size) {
          this.missingGlassesCount = ids.size - approved.length;
          this.eyewearError = true;
        } else {
          this.unresolvedGlassesIds = [];
          this.missingGlassesCount = 0;
          this.eyewearRoster = students;
        }
        this.eyewearLoading = false;
        this.cdr.markForCheck();
      },
      error: () => {
        if (generation !== this.rosterGeneration) return;
        this.eyewearLoading = false;
        this.eyewearError = true;
        this.missingGlassesCount = 0;
        this.loadedEyewearRoster = undefined;
        this.cdr.markForCheck();
      }
    });
  }

  inParticipantGroup(student: StudentDto) {
    return !this.exam.allowedGroup || student.group === this.exam.allowedGroup;
  }

  approveGlasses(id: string) {
    const student = this.eyewearRoster?.find(s => s.id === id);
    if (!student || !this.inParticipantGroup(student) || this.approvedStudents.includes(student)) return;
    this.approvedStudents.push(student);
  }

  groups: string[] = [];
  groupsError = false;
  private policyVersion = 1;
  editingExamId: number | null = null;
  loadingExam = false;
  lockedByAttempts = false;
  staleConflict = false;
  duplicating = false;

  ngOnInit() {
    this.groupService.getAll().subscribe({
      next: groups => { this.groups = groups; this.cdr.markForCheck(); },
      error: () => { this.groupsError = true; this.cdr.markForCheck(); }
    });
    const rawId = this.route?.snapshot?.paramMap?.get('id');
    const parsedId = rawId ? Number(rawId) : NaN;
    if (Number.isInteger(parsedId) && parsedId > 0) {
      const savedMessage = typeof history !== 'undefined' && typeof history.state?.savedMessage === 'string'
        ? history.state.savedMessage
        : '';
      this.loadForEditing(parsedId, savedMessage);
    }
  }

  loadForEditing(id: number, preservedSuccessMsg = '') {
    const generation = ++this.authoringGeneration;
    this.rosterGeneration++;
    this.eyewearLoading = this.eyewearError = false;
    this.missingGlassesCount = 0;
    this.eyewearRoster = undefined;
    this.loadedEyewearRoster = undefined;
    this.editingExamId = id;
    this.loadingExam = true;
    this.staleConflict = false;
    this.errorMsg = '';
    this.successMsg = preservedSuccessMsg;
    this.examService.getAuthoring(id).subscribe({
      next: (data: ExamAuthoringDto) => {
        if (generation !== this.authoringGeneration) return;
        this.loadingExam = false;
        this.policyVersion = data.policyVersion ?? 1;
        this.lockedByAttempts = data.hasAttempts;
        const plan = { ...(data.proctoring ?? preset('Verified')), recordScreen: data.recordScreen,
          recordQuestionActivity: data.recordQuestionActivity || data.estimateGaze || data.requireDeskCamera };
        if (data.requireDeskCamera && plan.deskCamera === 'Off') plan.deskCamera = 'RecordAndAnalyzePaper';
        if (data.allowSpeech && plan.microphone === 'RecordAndFlagSpeech') plan.microphone = 'RecordOnly';
        this.exam = {
          proctoring: plan,
          title: data.title,
          description: data.description ?? '',
          startTime: data.scheduledStartLocal,
          timeZoneId: data.timeZoneId || 'Europe/Chisinau',
          durationMinutes: data.durationMinutes,
          lobbyMinutes: data.lobbyMinutes,
          entryWindowMinutes: data.entryWindowMinutes,
          disconnectPolicy: data.disconnectPolicy,
          allowedGroup: data.allowedGroup ?? '',
          maxAttempts: data.maxAttempts,
          passingScore: data.passingScore,
          estimateGaze: data.estimateGaze,
          allowDigitalScratchpad: data.allowDigitalScratchpad,
          allowSpeech: data.allowSpeech,
          flagHeadMovement: data.flagHeadMovement,
          shuffleQuestions: data.shuffleQuestions,
          shuffleOptions: data.shuffleOptions,
          allowBook: data.allowedObjects.includes('book'),
          allowLaptop: data.allowedObjects.includes('laptop'),
        };
        this.questions.forEach(q => this.removeAudio(q));
        this.questions = data.questions.length > 0
          ? data.questions.map(authoringQuestion)
          : [createQuestion()];
        this.approvedStudents = [];
        this.unresolvedGlassesIds = data.glassesStudentIds ?? [];
        if (this.unresolvedGlassesIds.length) this.loadEyewearRoster();
        else this.checkGroupPhotos();
        this.cdr.markForCheck();
      },
      error: (err) => {
        if (generation !== this.authoringGeneration) return;
        this.staleConflict = true;
        this.loadingExam = false;
        this.errorMsg = err.error?.message || 'Could not load the exam for editing.';
        this.cdr.markForCheck();
      }
    });
  }

  reloadLatest() {
    if (this.editingExamId) {
      this.loadForEditing(this.editingExamId);
    }
  }

  duplicateCurrentExam() {
    if (!this.editingExamId || this.duplicating) return;
    this.duplicating = true;
    this.errorMsg = '';
    this.examService.duplicate(this.editingExamId).subscribe({
      next: (copy) => {
        this.duplicating = false;
        if (this.router) {
          void this.router.navigate(['/edit-exam', copy.id]);
        }
        this.loadForEditing(copy.id);
        this.successMsg = `Cloned into exam #${copy.id}. Adjust the schedule and save when ready.`;
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.duplicating = false;
        this.errorMsg = err.error?.message || 'Could not duplicate the exam.';
        this.cdr.markForCheck();
      }
    });
  }
  ifBalancedEnableLog(policy: string) {
    if (policy === 'Balanced') this.exam.proctoring.recordQuestionActivity = true;
  }

  get participantCount() {
    return this.loadedEyewearRoster?.filter(s => this.inParticipantGroup(s)).length ?? 0;
  }

  get missingPortraits(): number | undefined {
    return this.loadedEyewearRoster?.filter(s => this.inParticipantGroup(s) && !s.photoUrl).length;
  }

  exam = {
    proctoring: preset('Verified'),
    title: '',
    description: '',
    startTime: '',
    timeZoneId: 'Europe/Chisinau',
    durationMinutes: 60,
    lobbyMinutes: 15,
    entryWindowMinutes: 0,
    disconnectPolicy: 'Strict' as 'Strict' | 'Balanced' | 'Lenient',
    allowedGroup: '', maxAttempts: 1, passingScore: 60, estimateGaze: false, allowDigitalScratchpad: false, allowSpeech: false, flagHeadMovement: true, shuffleQuestions: false, shuffleOptions: false, allowBook: false, allowLaptop: false,
  };

  questions: Question[] = [];
  saving = false;
  errorMsg = '';
  successMsg = '';

  constructor(
    private students: StudentService,
    private groupService: GroupService,
    private examService: ExamService,
    private cdr: ChangeDetectorRef,
    @Optional() private route?: ActivatedRoute,
    @Optional() private router?: Router,
  ) {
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
    q.existingAudio = undefined;
    q.audioError = '';
  }

  async attachAudio(q: Question, input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = '';
    if (!file || q.audioLoading) return;
    q.audioLoading = true;
    q.audioError = '';
    try {
      const used = this.questions.reduce((sum, item) => sum + (item === q ? 0 : (item.audio?.bytes ?? item.existingAudio?.bytes ?? 0)), 0);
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
    if (this.lockedByAttempts || this.loadingExam || this.unresolvedGlassesIds.length) return false;
    if (this.questions.reduce((sum, q) => sum + (q.audio?.bytes ?? q.existingAudio?.bytes ?? 0), 0) > examAudioLimit) return false;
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

  createExam(isDraft = false) {
    if (!this.isValid()) {
      this.errorMsg = 'Check the schedule, required fields and answer options.';
      return;
    }

    this.saving = true;
    this.errorMsg = '';

    const payload = {
      proctoring: { ...this.exam.proctoring },
      isDraft, expectedPolicyVersion: this.policyVersion,
      title:           this.exam.title,
      description:     this.exam.description,
      scheduledStartLocal: this.exam.startTime || undefined,
      timeZoneId: this.exam.timeZoneId,
      durationMinutes: this.exam.durationMinutes,
      lobbyMinutes: this.exam.lobbyMinutes,
      entryWindowMinutes: this.exam.entryWindowMinutes,
      allowedGroup: this.exam.allowedGroup.trim() || undefined, maxAttempts: this.exam.maxAttempts, passingScore: this.exam.passingScore,
      recordScreen: this.exam.proctoring.recordScreen,
      estimateGaze: this.exam.estimateGaze,
      glassesStudentIds: this.approvedStudents.map(s => s.id),
      disconnectPolicy: this.exam.disconnectPolicy,
      recordQuestionActivity: this.exam.proctoring.recordQuestionActivity,
      requireDeskCamera: this.exam.proctoring.deskCamera !== 'Off',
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
        preserveAudioQuestionId: !q.audio && q.existingAudio ? q.existingAudio.questionId : undefined,
        orderIndex:   i,
        options:      q.options.map(o => o.text),
      })),
    };

    const request = this.editingExamId
      ? this.examService.update(this.editingExamId, payload)
      : this.examService.create(payload);

    request
      .subscribe({
        next: saved => {
          const savedMessage = isDraft ? 'Draft saved. Hidden from students.' : 'Exam published.';
          this.staleConflict = false;
          // A save replaces question IDs. Refresh preserved audio references before another edit.
          if (saved?.id && this.router) {
            if (this.editingExamId) this.loadForEditing(saved.id, savedMessage);
            else void this.router.navigate(['/edit-exam', saved.id], { state: { savedMessage } });
          }
          this.successMsg = savedMessage;
          this.saving = false; this.cdr.markForCheck();
        },
        error: (err) => {
          if (err.status === 409) {
            if (err.error?.code === 'exam_updated') {
              this.staleConflict = true;
              this.lockedByAttempts = false;
            } else {
              this.lockedByAttempts = true;
              this.staleConflict = false;
            }
          }
          this.errorMsg = err.error?.message ?? 'Server error.';
          this.saving = false; this.cdr.markForCheck();
        },
      });
  }
}
