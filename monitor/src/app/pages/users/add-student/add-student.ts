import { Component, OnInit, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { GroupService } from '../../../services/group.service';
import { RouterLink } from '@angular/router';
import { StudentService } from '../../../services/student.service';

@Component({
  selector: 'app-add-student',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './add-student.html',
  styleUrls: ['../editor.css', '../../../../styles/fields.css', './add-student.css']
})
export class AddStudentComponent implements OnInit {
  previewUrl: string | ArrayBuffer | null = null;
  selectedFile: File | null = null;
  
  availableGroups: string[] = [];
  
  newForm = {
    name: '',
    group: '',
    login: '',
    pass: ''
  };

  createdId = '';
  isSaving = false;
  copySuccess = false;
  errorMessage = '';

  constructor(
    private router: Router,
    private cdr: ChangeDetectorRef,
    private groupService: GroupService,
    private studentService: StudentService
  ) {}

  ngOnInit() {
    this.generateCredentials();
    this.groupService.getAll().subscribe({
      next: groups => { this.availableGroups = groups; this.cdr.markForCheck(); },
      error: () => { this.errorMessage = 'Could not load groups. Refresh the page.'; this.cdr.markForCheck(); }
    });
  }

  // Transliterate Cyrillic names for username suggestions.
  transliterate(text: string): string {
    const map: Record<string, string> = {
      'а': 'a', 'б': 'b', 'в': 'v', 'г': 'h', 'ґ': 'g', 'д': 'd', 'е': 'e', 'є': 'ye', 'ж': 'zh',
      'з': 'z', 'и': 'y', 'і': 'i', 'ї': 'yi', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n',
      'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'kh', 'ц': 'ts',
      'ч': 'ch', 'ш': 'sh', 'щ': 'shch', 'ю': 'yu', 'я': 'ya', 'ь': '', 'ъ': '', 'э': 'e', 'ы': 'y'
    };
    return text.toLowerCase().split('').map(c => map[c] !== undefined ? map[c] : c).join('').replace(/[^a-z0-9]/g, '');
  }

  onNameChange() {
    if (!this.newForm.name.trim()) return;
    this.generateCredentials();
  }

  generateCredentials() {
    const cleanName = this.newForm.name.trim();
    let loginBase = '';

    if (cleanName) {
      const parts = cleanName.split(/\s+/).filter(Boolean);
      if (parts.length >= 2) {
        // e.g. "Alex King" -> a.king
        const first = this.transliterate(parts[0]);
        const last = this.transliterate(parts[parts.length - 1]);
        loginBase = `${first[0] || 's'}.${last}`;
      } else {
        loginBase = this.transliterate(parts[0]);
      }
    }

    if (!loginBase) {
      loginBase = 'student';
    }

    // Add 2-digit unique suffix for collision resistance
    const randNum = Math.floor(10 + Math.random() * 90);
    this.newForm.login = `${loginBase}_${randNum}`;

    const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!#%';
    const random = crypto.getRandomValues(new Uint32Array(20));
    this.newForm.pass = Array.from(random, n => alphabet[n % alphabet.length]).join('');

    this.copySuccess = false;
    this.cdr.detectChanges();
  }

  selectGroup(grp: string) {
    this.newForm.group = grp;
    this.cdr.detectChanges();
  }

  copyCredentials() {
    const text = `Student: ${this.newForm.name || 'Student'}\nGroup: ${this.newForm.group}\nUsername: ${this.newForm.login}\nPassword: ${this.newForm.pass}`;
    Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => {
      this.copySuccess = true;
      setTimeout(() => {
        this.copySuccess = false;
        this.cdr.detectChanges();
      }, 3000);
      this.cdr.detectChanges();
    }).catch(() => {
      this.errorMessage = 'Clipboard unavailable. Copy the username and password manually.';
      this.cdr.markForCheck();
    });
  }

  onFile = (e: any) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.type !== 'image/jpeg' || file.size > 4 * 1024 * 1024) {
      this.errorMessage = 'Choose a JPEG photo up to 4 MB.'; e.target.value = ''; return;
    }
    this.errorMessage = '';
    this.selectedFile = file;

    const reader = new FileReader();
    reader.onload = () => {
      this.previewUrl = reader.result;
      this.cdr.detectChanges(); 
    };
    reader.readAsDataURL(file);
  };

  save = () => {
    if (this.isSaving || this.createdId) return;
    if (!this.newForm.name.trim() || !this.newForm.login.trim() || !this.newForm.pass || !this.newForm.group) {
      this.errorMessage = 'Complete all required fields.';
      return;
    }

    this.isSaving = true;
    this.studentService.create({
      fullName: this.newForm.name.trim(),
      login: this.newForm.login.trim(),
      password: this.newForm.pass.trim(),
      group: this.newForm.group,
      role: 'Student'
    }).subscribe({
      next: (created) => {
        if (!this.selectedFile || !created?.id) {
          this.router.navigate(['/students']);
          return;
        }
        this.studentService.uploadPhoto(created.id, this.selectedFile).subscribe({
          next: () => this.router.navigate(['/students']),
          error: () => {
            this.createdId = created.id;
            this.isSaving = false;
            this.errorMessage = 'Account created, but the photo upload failed. Open the profile to retry.';
            this.cdr.markForCheck();
          }
        });
      },
      error: (err) => {
        this.isSaving = false;
        this.errorMessage = err.status === 401 || err.status === 403
          ? 'Sign in as a teacher to add students.'
          : err.error?.message ?? 'Could not create the student account.';
        this.cdr.markForCheck();
      }
    });
  };
}
