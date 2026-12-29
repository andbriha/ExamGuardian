import { pcmWave } from './listening-audio';
import { ExamService } from '../../../services/exam.service';
import { EMPTY } from 'rxjs';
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
    expect(component.exam.recordQuestionActivity).toBeTrue();
    policy.value = 'Lenient';
    policy.dispatchEvent(new Event('change'));
    expect(component.exam.disconnectPolicy).toBe('Lenient');
  });

  it('creates a written prompt without a choice key', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.recordQuestionActivity).toBeFalse();
    component.exam.recordQuestionActivity = true;
    component.exam.recordScreen = false;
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
    expect(component.exam.requireDeskCamera).toBeFalse();
    component.exam.requireDeskCamera = true;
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
});
