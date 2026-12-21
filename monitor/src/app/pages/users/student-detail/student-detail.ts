import { Component, OnInit, OnDestroy, ChangeDetectorRef, DestroyRef, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, RouterModule, Router } from '@angular/router';
import { StudentService, StudentDto } from '../../../services/student.service';

@Component({
  selector: 'app-student-detail',
  standalone: true,
  imports: [CommonModule, RouterModule],
  templateUrl: './student-detail.html',
  styleUrls: ['../editor.css', '../../../../styles/fields.css', './student-detail.css']
})
export class StudentDetailComponent implements OnInit, OnDestroy {
  private readonly destroyed = inject(DestroyRef);
  busy = false;
  confirmDelete = false;
  student: StudentDto | null = null;
  photoUrl: string = '';
  isLoading = true;
  errorMessage = '';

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
        this.busy = true;
        this.studentService.getPhoto(id).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
          next: blob => this.showPhoto(blob),
          error: err => {
            this.busy = false;
            if (err.status !== 404) this.errorMessage = 'Could not load the reference photo.';
            this.cdr.markForCheck();
          }
        });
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
    if (!file || !this.student || this.busy) return;
    if (file.type !== 'image/jpeg' || file.size > 4 * 1024 * 1024) {
      this.errorMessage = 'Choose a JPEG photo up to 4 MB.';
      return;
    }
    this.busy = true;
    this.errorMessage = '';
    this.studentService.uploadPhoto(this.student.id, file).pipe(takeUntilDestroyed(this.destroyed)).subscribe({
      next: () => this.showPhoto(file),
      error: err => {
        this.busy = false;
        this.errorMessage = err.error?.message || 'Could not upload the photo.';
        this.cdr.markForCheck();
      }
    });
  }

  deleteStudent() {
    if (!this.student || !this.confirmDelete || this.busy) return;
    this.busy = true;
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
