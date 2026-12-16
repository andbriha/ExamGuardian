import { Component, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../services/auth.service';

@Component({
  selector: 'app-auth',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './auth.component.html',
  styleUrl: './auth.component.css'
})
export class AuthComponent {
  visible = false;
  login = '';
  password = '';
  isLoading = false;
  errorMessage = '';

  constructor(private authService: AuthService, private router: Router, private cdr: ChangeDetectorRef) {}

  onLoginSubmit() {
    if (this.isLoading || !this.login || !this.password) return;

    this.isLoading = true;
    this.errorMessage = '';

    this.authService.login(this.login, this.password).subscribe({
      next: (response) => {
        this.isLoading = false;
        this.cdr.markForCheck();
        if (response.response.role !== "Examiner") { this.authService.logout(); this.errorMessage = "The panel is available only to teachers. Use the student client for your exam."; return; }
        this.router.navigate(['/exams']);
      },
      error: (err) => {
        this.isLoading = false;
        this.cdr.markForCheck();
        this.errorMessage = err.error?.message ?? 'Invalid username or password';
      }
    });
  }
}
