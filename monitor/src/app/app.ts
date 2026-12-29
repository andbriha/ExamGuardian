import { Component, ChangeDetectorRef, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Subscription } from 'rxjs';
import { AuthService } from './services/auth.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit, OnDestroy {
  private authSubscription?: Subscription;
  userLogin: string | null = null;
  menuOpen = false;
  private readonly laptop = window.matchMedia('(max-width: 1180px)');
  private sidebarChoice?: boolean;
  get compact() { return this.sidebarChoice ?? this.laptop.matches; }
  toggleSidebar() { this.sidebarChoice = !this.compact; }
  private readonly onResize = () => this.cdr.markForCheck();
  isLoggedIn: boolean = false;

  constructor(
    public authService: AuthService,
    private router: Router,
    private cdr: ChangeDetectorRef,
  ) {}

  ngOnInit() {
    this.laptop.addEventListener('change', this.onResize);
    this.authSubscription = this.authService.stateChanged.subscribe(() => {
      this.checkAuth();
      this.cdr.markForCheck();
    });
  }

  ngOnDestroy() {
    this.laptop.removeEventListener('change', this.onResize);
    this.authSubscription?.unsubscribe();
  }

  checkAuth() {
    this.isLoggedIn = this.authService.isAuthenticated();
    this.userLogin = this.authService.getLogin();
  }

  get section() {
    const path = this.router.url.split(/[?#]/)[0];
    if (path.startsWith('/monitor/')) return 'monitoring';
    if (path.startsWith('/violation/')) return 'reports';
    if (path.startsWith('/student/') || path === '/import-students') return 'students';
    return path === '/create-exam' ? 'exams' : '';
  }

  logout() {
    this.authService.logout();
    this.checkAuth();
    this.router.navigate(['/login']);
  }
}
