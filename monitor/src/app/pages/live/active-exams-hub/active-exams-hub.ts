import { Component, OnInit, DestroyRef, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';
import { ExamService } from '../../../services/exam.service';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, EMPTY, exhaustMap, startWith, interval } from 'rxjs';

export interface ActiveExamView {
  id: string;
  title: string;
  groupName: string;
  lobbyOpen?: boolean;
  lobbyStudents: string[];
  activeStudents: number;
  totalStudents: number;
  startTime: string;
  entryClosesUtc?: string;
  durationMinutes: number;
}

@Component({
  selector: 'app-active-exams-hub',
  standalone: true,
  imports: [CommonModule, RouterModule],
  templateUrl: './active-exams-hub.html',
  styleUrl: './active-exams-hub.css'
})
export class ActiveExamsHubComponent implements OnInit {
  activeExams: ActiveExamView[] = [];
  isLoading = true;
  errorMessage = '';

  constructor(
    private examService: ExamService,
    private destroyRef: DestroyRef,
    private cdr: ChangeDetectorRef
  ) {}

  ngOnInit() {
    interval(10000).pipe(
      startWith(0),
      exhaustMap(() => this.examService.getActiveSummary().pipe(
        catchError(err => {
          this.isLoading = false;
          this.errorMessage = 'Could not load exams: ' + (err.error?.message ?? err.message);
          this.cdr.markForCheck();
          return EMPTY;
        })
      )),
      takeUntilDestroyed(this.destroyRef)
    ).subscribe(exams => {
      this.errorMessage = '';
      this.isLoading = false;
      this.activeExams = exams.map(e => ({
        id: e.id.toString(),
        title: e.title,
        groupName: e.allowedGroup || 'All groups',
        lobbyOpen: e.lobbyOpen,
        lobbyStudents: e.lobbyStudents ?? [],
        activeStudents: e.activeAttempts,
        totalStudents: e.totalAttempts,
        startTime: e.scheduledStartTime ?? '',
        entryClosesUtc: e.entryWindowMinutes ? e.entryClosesUtc : undefined,
        durationMinutes: e.durationMinutes
      }));
      this.cdr.markForCheck();
    });
  }
}
