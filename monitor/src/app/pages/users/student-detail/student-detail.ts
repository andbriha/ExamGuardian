import { Component, OnInit, OnDestroy, ChangeDetectorRef, DestroyRef, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterModule, Router } from '@angular/router';
import { StudentService, StudentDto } from '../../../services/student.service';

@Component({
  selector: 'app-student-detail',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterModule],
  templateUrl: './student-detail.html',
  styleUrls: ['../editor.css', '../../../../styles/fields.css', './student-detail.css']
})
export class StudentDetailComponent implements OnInit, OnDestroy {
  private readonly destroyed = inject(DestroyRef);
  busy = false;
  confirmDelete = false;
  confirmAnonymize = false;
  anonymizeReason = '';
  student: StudentDto | null = null;
  photoUrl: string = '';
  isLoading = true;
  errorMessage = '';
  statusMessage = '';

  constructor(
    private route: ActivatedRoute,
    private router: Router,
    private studentService: StudentService,
    private cdr: ChangeDetectorRef
  ) {}

  ngOnInit() {
    const id = this.route.snapshot.paramMap.get('id');
    if (!id) {
      this.router.navigate(['/students']);
      return;
    }

    this.studentService.getById(id).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: (data) => {
        this.student = data;
        if (!data.anonymizedAt) {
          this.busy = true;
          this.studentService.getPhoto(id).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
            next: blob => this.showPhoto(blob),
            error: err => {
              this.busy = false;
              if (err.status !== 404) this.errorMessage = 'Could not load the reference photo.';
              this.cdr.markForCheck();
            }
          });
        }
        this.isLoading = false;
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.isLoading = false;
        this.errorMessage = err.error?.message || 'Could not load the student profile.';
        this.cdr.markForCheck();
      }
    });
  }

  ngOnDestroy() { this.clearPhoto(); }

  clearPhoto() {
    if (this.photoUrl) URL.revokeObjectURL(this.photoUrl);
    this.photoUrl = '';
  }

  private showPhoto(blob: Blob) {
    this.clearPhoto();
    this.photoUrl = URL.createObjectURL(blob);
    this.busy = false;
    this.cdr.markForCheck();
  }

  upload(input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = '';
    if (!file || !this.student || this.busy || this.student.anonymizedAt) return;
    if (file.type !== 'image/jpeg' || file.size > 4 * 1024 * 1024) {
      this.errorMessage = 'Choose a JPEG photo up to 4 MB.';
      return;
    }
    this.busy = true;
    this.errorMessage = '';
    this.statusMessage = '';
    this.studentService.uploadPhoto(this.student.id, file).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: () => {
        this.statusMessage = 'Reference photo updated.';
        this.showPhoto(file);
      },
      error: err => {
        this.busy = false;
        this.errorMessage = err.error?.message || 'Could not upload the photo.';
        this.cdr.markForCheck();
      }
    });
  }

  removePhoto() {
    if (!this.student || !this.photoUrl || this.busy || this.student.anonymizedAt) return;
    this.busy = true;
    this.errorMessage = '';
    this.statusMessage = '';
    this.studentService.deletePhoto(this.student.id).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: () => {
        this.clearPhoto();
        this.busy = false;
        this.statusMessage = 'Reference photo removed.';
        this.cdr.markForCheck();
      },
      error: err => {
        this.busy = false;
        this.errorMessage = err.error?.message || 'Could not remove the reference photo.';
        this.cdr.markForCheck();
      }
    });
  }

  exportPersonalData() {
    if (!this.student || this.busy) return;
    this.busy = true;
    this.errorMessage = '';
    this.statusMessage = '';
    const studentId = this.student.id;
    this.studentService.exportPersonalData(studentId).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: blob => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `personal-data-${studentId}.json`;
        link.click();
        URL.revokeObjectURL(url);
        this.busy = false;
        this.statusMessage = 'Personal data export downloaded (GDPR Art. 15 / 20).';
        this.cdr.markForCheck();
      },
      error: err => {
        this.busy = false;
        this.errorMessage = err.error?.message || 'Could not export personal data.';
        this.cdr.markForCheck();
      }
    });
  }

  anonymizeStudent() {
    if (!this.student || !this.confirmAnonymize || this.busy || this.student.anonymizedAt) return;
    this.busy = true;
    this.errorMessage = '';
    this.statusMessage = '';
    this.studentService.anonymize(this.student.id, this.anonymizeReason.trim()).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: res => {
        this.clearPhoto();
        this.student = {
          ...this.student!,
          fullName: `Anonymized Student (${this.student!.id.replace(/-/g, '').slice(0, 8)})`,
          login: `anon_${this.student!.id.replace(/-/g, '')}`,
          group: undefined,
          photoUrl: undefined,
          anonymizedAt: res.anonymizedAtUtc,
        };
        this.busy = false;
        this.confirmAnonymize = false;
        this.anonymizeReason = '';
        this.statusMessage = `Account de-identified and media removed from ${res.purgedSessionCount} attempt(s).`;
        this.cdr.markForCheck();
      },
      error: err => {
        this.busy = false;
        this.errorMessage = err.error?.message || 'Could not de-identify this account. Roster administrator access is required.';
        this.confirmAnonymize = false;
        this.cdr.markForCheck();
      }
    });
  }

  deleteStudent() {
    if (!this.student || !this.confirmDelete || this.busy) return;
    this.busy = true;
    this.errorMessage = '';
    this.statusMessage = '';
    this.studentService.delete(this.student.id).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: () => this.router.navigate(['/students']),
      error: err => {
        this.errorMessage = err.error?.message || 'Could not delete the profile.';
        this.busy = this.confirmDelete = false;
        this.cdr.markForCheck();
      }
    });
  }
}
