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

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('keeps digital notes opt-in and independent from the monitoring rules', () => {
    const create = spyOn(TestBed.inject(ExamService), 'create').and.returnValue(EMPTY);
    expect(component.exam.allowDigitalScratchpad).toBeFalse();
    component.exam.title = 'Geometry';
    component.exam.startTime = '2027-04-15T10:00';
    component.exam.allowDigitalScratchpad = true;
    component.questions[0].text = 'Select a number';
    component.questions[0].options.forEach((option, index) => option.text = String(index));
    component.createExam();
    expect(create).toHaveBeenCalledWith(jasmine.objectContaining({
      allowDigitalScratchpad: true, flagHeadMovement: true, allowedObjects: []
    }));
  });
});
