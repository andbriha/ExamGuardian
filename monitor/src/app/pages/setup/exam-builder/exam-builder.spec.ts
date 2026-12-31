import { pcmWave } from './listening-audio';
import { ExamService } from '../../../services/exam.service';
import { StudentDto, StudentService } from '../../../services/student.service';
import { EMPTY, of, Subject, throwError } from 'rxjs';
import { provideZonelessChangeDetection } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ExamBuilderComponent } from './exam-builder';

describe('ExamBuilderComponent', () => {
  let component: ExamBuilderComponent;
  let fixture: ComponentFixture<ExamBuilderComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
      imports: [ExamBuilderComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(ExamBuilderComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('starts with Verified and keeps the chosen preset in a draft', async () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    const profiles = fixture.nativeElement.querySelectorAll('.profiles button') as NodeListOf<HTMLButtonElement>;
    expect(profiles[2].getAttribute('aria-pressed')).toBe('true');
    expect(component.exam.proctoring.verifySpeech).toBeTrue();
    profiles[1].click();
    fixture.detectChanges();
    expect(component.exam.proctoring).toEqual(jasmine.objectContaining({
      profile: 'Standard', microphone: 'Off', identity: 'Off', faceCamera: 'RecordAndAnalyze'
    }));
    profiles[0].click();
    fixture.detectChanges();
    await fixture.whenStable();
    expect(fixture.nativeElement.querySelector('app-proctoring-settings dl').textContent).toContain('no profile photo');
    component.exam.title = 'Practice';
    component.exam.startTime = '2027-04-15T10:00';
    component.questions = [];
    component.addQuestion('written');
    component.questions[0].text = 'Explain';
    component.createExam(true);
    const saved = create.calls.mostRecent().args[0];
    expect(saved.isDraft).toBeTrue();
    expect(saved.recordScreen).toBeFalse();
    expect(saved.proctoring).toEqual(jasmine.objectContaining({
      profile: 'Light', checkIn: 'AccountOnly', faceCamera: 'Off', microphone: 'Off', lockdown: false
    }));
  });

  it('removes dependent checks when the camera is switched off and leaves them off on re-enable', async () => {
    await fixture.whenStable();
    const [entry, camera, mic, desk] = Array.from(
      fixture.nativeElement.querySelectorAll('app-proctoring-settings select') as NodeListOf<HTMLSelectElement>);
    camera.value = 'Off';
    camera.dispatchEvent(new Event('change', { bubbles: true }));
    fixture.detectChanges();
    await fixture.whenStable();
    expect([entry, mic, desk].every(s => s.disabled)).toBeTrue();
    expect(component.exam.proctoring).toEqual(jasmine.objectContaining({
      checkIn: 'AccountOnly', microphone: 'Off', verifySpeech: false, identity: 'Off', manualFallback: false
    }));
    camera.value = 'RecordOnly';
    camera.dispatchEvent(new Event('change', { bubbles: true }));
    fixture.detectChanges();
    expect(component.exam.proctoring.microphone).toBe('Off');
    expect(component.exam.proctoring.identity).toBe('Off');
    expect(component.exam.flagHeadMovement).toBeFalse();
  });

  it('checks portraits for just the selected group and reuses the loaded roster', () => {
    const students = spyOn(TestBed.inject(StudentService), 'getAll').and.returnValue(of([
      { id: '1', login: 'a', fullName: 'A', role: 'Student', group: 'A' },
      { id: '2', login: 'b', fullName: 'B', role: 'Student', group: 'B', photoUrl: 'b.jpg' },
    ]));
    component.exam.allowedGroup = 'A';
    component.changeParticipantGroup();
    expect(component.missingPortraits).toBe(1);
    component.exam.allowedGroup = 'B';
    component.changeParticipantGroup();
    expect(component.participantCount).toBe(1);
    expect(component.missingPortraits).toBe(0);
    expect(students).toHaveBeenCalledTimes(1);
  });

  it('defaults to a fixed deadline and sends only valid entry windows', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.entryWindowMinutes).toBe(0);
    component.exam.title = 'Pilot';
    component.exam.startTime = '2027-04-15T10:00';
    component.questions = [];
    component.addQuestion('written');
    component.questions[0].text = 'Explain your answer';
    for (const minutes of [-1, 0.5, 181]) {
      component.exam.entryWindowMinutes = minutes;
      expect(component.isValid()).toBeFalse();
    }
    component.exam.entryWindowMinutes = 15;
    component.createExam();
    expect(create.calls.mostRecent().args[0].entryWindowMinutes).toBe(15);
  });

  it('requires activity logging for balanced review only', async () => {
    await fixture.whenStable();
    const policy = fixture.nativeElement.querySelector('#disconnect-policy') as HTMLSelectElement;
    expect(policy.value).toBe('Strict');
    policy.value = 'Balanced';
    policy.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    await fixture.whenStable();
    expect(component.exam.disconnectPolicy).toBe('Balanced');
    expect(component.exam.proctoring.recordQuestionActivity).toBeTrue();
    policy.value = 'Lenient';
    policy.dispatchEvent(new Event('change'));
    expect(component.exam.disconnectPolicy).toBe('Lenient');
  });

  it('creates a written prompt without a choice key', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.proctoring.recordQuestionActivity).toBeTrue();
    component.exam.proctoring.recordQuestionActivity = true;
    component.exam.proctoring.recordScreen = false;
    component.exam.title = 'Essay';
    component.exam.startTime = '2027-04-15T10:00';
    component.questions = [];
    component.addQuestion('written');
    component.questions[0].text = 'Describe your day';
    component.createExam();
    expect(create.calls.mostRecent().args[0]).toEqual(jasmine.objectContaining({
      recordQuestionActivity: true, recordScreen: false, estimateGaze: false, requireDeskCamera: false
    }));
    expect(create.calls.mostRecent().args[0].questions[0]).toEqual(jasmine.objectContaining({
      written: true, options: []
    }));
  });

  it('checks blank counts, accepted spellings and distinct matching pairs', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    component.exam.title = 'English';
    component.exam.startTime = '2027-04-15T10:00';
    component.questions = [];
    component.addQuestion('gaps');
    component.addQuestion('matching');
    const [gaps, pairs] = component.questions;
    gaps.text = 'Favourite';
    gaps.interaction!.rows[0].solution = 'colour | color';
    pairs.text = 'Match the pairs';
    pairs.interaction!.rows = [{prompt:'A', solution:'X'}, {prompt:'B', solution:'X'}];
    expect(component.isValid()).toBeFalse();
    pairs.interaction!.rows[1].solution = 'Y';
    expect(component.isValid()).toBeFalse();
    gaps.text = 'Favourite ___';
    component.createExam();
    expect(create.calls.mostRecent().args[0].questions[0].interaction?.rows[0].accepted).toEqual(['colour', 'color']);
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('keeps digital notes opt-in and independent from the monitoring rules', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.proctoring.deskCamera).toBe('Off');
    component.exam.proctoring.deskCamera = 'RecordAndAnalyzePaper';
    expect(component.exam.allowDigitalScratchpad).toBeFalse();
    component.exam.title = 'Geometry';
    component.exam.startTime = '2027-04-15T10:00';
    component.exam.allowDigitalScratchpad = true;
    component.questions[0].text = 'Select a number';
    component.questions[0].options.forEach((option, index) => option.text = String(index));
    component.createExam();
    expect(create).toHaveBeenCalledWith(jasmine.objectContaining({
      requireDeskCamera: true, allowDigitalScratchpad: true, flagHeadMovement: true, allowedObjects: []
    }));
  });

  it('renumbers a multiple-answer key after removal and sends the selected set', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    component.exam.title = 'Listening';
    component.exam.startTime = '2027-04-15T10:00';
    component.addQuestion('multipleChoice');
    component.removeQuestion(0);
    const q = component.questions[0];
    q.text = 'Which words did you hear?';
    q.options.forEach((option, i) => option.text = String(i));
    component.toggleOption(q, 3);
    expect(component.isValid()).toBeFalse();
    component.toggleOption(q, 0);
    component.removeOption(q, 1);
    expect(q.correctIndices).toEqual([0, 2]);
    component.createExam();
    expect(create.calls.mostRecent().args[0].questions[0].correctIndices).toEqual([0, 2]);
  });

  it('previews a converted audio clip and clears it on removal', async () => {
    const wav = pcmWave(new Float32Array([0, 0.5, -0.5, 0]));
    const file = new File([wav], 'words.wav', {type: 'audio/wav'});
    const q = component.questions[0];
    await component.attachAudio(q, {files: [file]} as unknown as HTMLInputElement);
    expect(q.audioError).toBe('');
    expect(q.audio?.base64).toMatch(/^UklGR/);
    const revoke = spyOn(URL, 'revokeObjectURL').and.callThrough();
    component.removeAudio(q);
    expect(revoke).toHaveBeenCalledTimes(1);
    expect(q.audio).toBeUndefined();
  });

  it('defaults shuffling off and sends flags when enabled', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.shuffleQuestions).toBeFalse();
    expect(component.exam.shuffleOptions).toBeFalse();
    component.exam.title = 'Randomized exam';
    component.exam.startTime = '2027-04-15T10:00';
    component.exam.shuffleQuestions = true;
    component.exam.shuffleOptions = true;
    component.questions[0].text = 'Pick one';
    component.questions[0].options.forEach((option, index) => option.text = String(index));
    component.createExam();
    expect(create).toHaveBeenCalledWith(jasmine.objectContaining({
      shuffleQuestions: true, shuffleOptions: true
    }));
  });

  it('loads authoring details for editing, preserves existing audio, and locks when attempts exist', () => {
    const service = TestBed.inject(ExamService);
    spyOn(service, 'getAuthoring').and.returnValue({
      subscribe: (obs: { next: (v: unknown) => void }) => {
        obs.next({
          id: 42,
          title: 'Algorithms Midterm',
          description: 'Bring scratch paper',
          scheduledStartTime: '2027-05-10T08:00:00Z',
          scheduledStartLocal: '2027-05-10T11:00',
          timeZoneId: 'Europe/Chisinau',
          durationMinutes: 90,
          allowedGroup: 'CS-101',
          maxAttempts: 1,
          passingScore: 70,
          entryWindowMinutes: 15,
          lobbyMinutes: 10,
          recordScreen: true,
          estimateGaze: false,
          disconnectPolicy: 'Balanced',
          recordQuestionActivity: true,
          requireDeskCamera: true,
          allowDigitalScratchpad: true,
          allowSpeech: false,
          flagHeadMovement: true,
          shuffleQuestions: true,
          shuffleOptions: false,
          allowedObjects: ['book'],
          glassesStudentIds: [],
          hasAttempts: false,
          questions: [
            {
              id: 77,
              text: 'Listen and choose',
              points: 2,
              reportCategory: 'Listening',
              written: false,
              multipleAnswers: true,
              correctIndex: 0,
              correctIndices: [0, 2],
              hasAudio: true,
              audioBytes: 32000,
              orderIndex: 0,
              options: ['Alpha', 'Beta', 'Gamma'],
            },
          ],
        });
        return { unsubscribe() {} };
      }
    } as never);
    const update = spyOn(service, 'update').and.returnValue(EMPTY);

    component.loadForEditing(42);
    expect(component.editingExamId).toBe(42);
    expect(component.lockedByAttempts).toBeFalse();
    expect(component.exam.allowBook).toBeTrue();
    expect(component.questions[0].kind).toBe('multipleChoice');
    expect(component.questions[0].correctIndices).toEqual([0, 2]);
    expect(component.questions[0].existingAudio).toEqual({ questionId: 77, bytes: 32000 });
    expect(component.isValid()).toBeTrue();

    component.exam.title = 'Algorithms Midterm (Updated)';
    component.createExam();
    expect(update).toHaveBeenCalledWith(42, jasmine.objectContaining({
      title: 'Algorithms Midterm (Updated)',
      questions: [jasmine.objectContaining({
        preserveAudioQuestionId: 77,
        correctIndices: [0, 2],
      })],
    }));

    component.lockedByAttempts = true;
    expect(component.isValid()).toBeFalse();
  });

  it('distinguishes stale version conflicts from attempt locks and preserves save confirmation', () => {
    const service = TestBed.inject(ExamService);
    const authoringPayload = {
      id: 42,
      title: 'Draft Exam',
      description: '',
      scheduledStartTime: '2027-05-10T06:00:00Z',
      scheduledStartLocal: '2027-05-10T09:00',
      timeZoneId: 'Europe/Chisinau',
      durationMinutes: 60,
      allowedGroup: '',
      maxAttempts: 1,
      passingScore: 60,
      entryWindowMinutes: 0,
      lobbyMinutes: 15,
      recordScreen: true,
      estimateGaze: false,
      disconnectPolicy: 'Strict' as const,
      recordQuestionActivity: false,
      requireDeskCamera: false,
      allowDigitalScratchpad: false,
      allowSpeech: false,
      flagHeadMovement: true,
      shuffleQuestions: false,
      shuffleOptions: false,
      allowedObjects: [],
      glassesStudentIds: [],
      hasAttempts: false,
      policyVersion: 2,
      isDraft: true,
      questions: [
        {
          id: 10,
          text: 'Question 1',
          points: 1,
          reportCategory: 'General',
          written: false,
          multipleAnswers: false,
          correctIndex: 0,
          hasAudio: false,
          audioBytes: 0,
          orderIndex: 0,
          options: ['A', 'B'],
        },
      ],
    };
    const getAuthoring = spyOn(service, 'getAuthoring').and.returnValue(of(authoringPayload));
    const update = spyOn(service, 'update');

    component.loadForEditing(42);
    expect(component.lockedByAttempts).toBeFalse();
    expect(component.staleConflict).toBeFalse();

    // Multi-tab 409 with code="exam_updated" must NOT lock the form as attempts_exist.
    update.and.returnValue(throwError(() => ({
      status: 409,
      error: { code: 'exam_updated', message: 'Another edit was saved. Reload the exam before editing again.' },
    })));
    component.createExam(true);
    expect(component.staleConflict).toBeTrue();
    expect(component.lockedByAttempts).toBeFalse();
    expect(component.isValid()).toBeTrue();

    // Reloading latest clears staleConflict.
    component.reloadLatest();
    expect(component.staleConflict).toBeFalse();
    expect(getAuthoring).toHaveBeenCalledTimes(2);

    const pending = new Subject<StudentDto[]>();
    const roster = spyOn(TestBed.inject(StudentService), 'getAll').and.returnValue(pending);
    const student = { id:'student-1', fullName:'Alex', login:'alex', role:'Student' };
    getAuthoring.and.returnValue(of({...authoringPayload, glassesStudentIds:[student.id]}));
    component.reloadLatest();
    expect(component.isValid()).toBeFalse();
    pending.error(new Error('Disconnected'));
    expect(component.isValid()).toBeFalse();
    roster.and.returnValue(of([]));
    component.loadEyewearRoster();
    expect(component.isValid()).toBeFalse();
    roster.and.returnValue(of([student]));
    component.loadEyewearRoster();
    expect(component.isValid()).toBeTrue();
    expect(component.approvedStudents).toEqual([student]);

    // Saving an edited draft preserves successMsg even though loadForEditing refreshes question IDs.
    update.and.returnValue(of({ id: 42 } as any));
    component.createExam(true);
    expect(update.calls.mostRecent().args[1].glassesStudentIds).toEqual([student.id]);
    expect(component.successMsg).toBe('Draft saved. Hidden from students.');
    expect(component.staleConflict).toBeFalse();

    // 409 with code="attempts_exist" locks editing.
    update.and.returnValue(throwError(() => ({
      status: 409,
      error: { code: 'attempts_exist', message: 'Attempts already started.' },
    })));
    component.createExam(false);
    expect(component.lockedByAttempts).toBeTrue();
    expect(component.staleConflict).toBeFalse();
  });

  it('ignores an old roster response after the participant group changes', () => {
    const oldRoster = new Subject<StudentDto[]>();
    spyOn(TestBed.inject(StudentService), 'getAll').and.returnValues(oldRoster, of([]));
    component.loadEyewearRoster();
    component.changeParticipantGroup();
    component.loadEyewearRoster();
    oldRoster.error(new Error('Old group unavailable'));
    expect(component.eyewearError).toBeFalse();
    expect(component.eyewearLoading).toBeFalse();
    expect(component.eyewearRoster).toEqual([]);
  });

  it('allows explicitly clearing deleted or anonymized students from glasses approvals without silent loss', () => {
    const service = TestBed.inject(ExamService);
    const students = TestBed.inject(StudentService);
    const kept = { id: 'stu-kept', fullName: 'Kept Student', login: 'kept', group: 'CS-1', role: 'Student' };
    spyOn(service, 'getAuthoring').and.returnValue(of({
      id: 77,
      title: 'Draft With Removed Student',
      description: '',
      scheduledStartTime: '2027-06-10T06:00:00Z',
      scheduledStartLocal: '2027-06-10T09:00',
      timeZoneId: 'Europe/Chisinau',
      durationMinutes: 60,
      allowedGroup: 'CS-1',
      maxAttempts: 1,
      passingScore: 60,
      entryWindowMinutes: 0,
      lobbyMinutes: 15,
      recordScreen: true,
      estimateGaze: false,
      disconnectPolicy: 'Strict',
      recordQuestionActivity: false,
      requireDeskCamera: false,
      allowDigitalScratchpad: false,
      allowSpeech: false,
      flagHeadMovement: true,
      shuffleQuestions: false,
      shuffleOptions: false,
      allowedObjects: [],
      glassesStudentIds: [kept.id, 'stu-deleted', 'stu-moved'],
      hasAttempts: false,
      policyVersion: 1,
      isDraft: true,
      questions: [
        {
          id: 1,
          text: 'Q1',
          points: 1,
          reportCategory: 'General',
          written: false,
          multipleAnswers: false,
          correctIndex: 0,
          hasAudio: false,
          audioBytes: 0,
          orderIndex: 0,
          options: ['A', 'B'],
        },
      ],
    }));
    const retry = new Subject<StudentDto[]>();
    const anonymized = { ...kept, id: 'stu-deleted', anonymizedAt: '2026-12-01T00:00:00Z' };
    const moved = { ...kept, id: 'stu-moved', group: 'CS-2' };
    const roster = [kept, anonymized, moved];
    spyOn(students, 'getAll').and.returnValues(of(roster), retry, of(roster));

    component.loadForEditing(77);
    expect(component.eyewearError).toBeTrue();
    expect(component.missingGlassesCount).toBe(2);
    expect(component.isValid()).toBeFalse();

    component.loadEyewearRoster();
    component.dismissMissingGlasses();
    expect(component.isValid()).toBeFalse();
    retry.error(new Error('Offline'));
    component.dismissMissingGlasses();
    expect(component.isValid()).toBeFalse();
    component.loadEyewearRoster();
    component.dismissMissingGlasses();
    expect(component.eyewearError).toBeFalse();
    expect(component.missingGlassesCount).toBe(0);
    expect(component.eyewearRoster).toEqual([kept, moved]);
    component.approveGlasses(moved.id);
    expect(component.approvedStudents).toEqual([kept]);
    expect(component.isValid()).toBeTrue();
  });
});
