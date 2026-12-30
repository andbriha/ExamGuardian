import { examinerGuard } from './auth/examiner.guard';
import { Routes } from '@angular/router';

import { AuthComponent } from './auth/auth.component';

export const routes: Routes = [
  { path: '', redirectTo: 'exams', pathMatch: 'full' },
  { path: 'login', component: AuthComponent, title: 'Sign in | ExamGuardian' },

  // Users
  {
    path: 'import-students',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/student-import/student-import').then(m => m.StudentImportComponent),
    title: 'Import students | ExamGuardian',
  },
  {
    path: 'groups',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/groups/groups').then(m => m.GroupsComponent),
    title: 'Academic groups | ExamGuardian',
  },
  {
    path: 'students',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/students/students').then(m => m.StudentsComponent),
    title: 'Student database | ExamGuardian',
  },
  {
    path: 'add-student',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/add-student/add-student').then(m => m.AddStudentComponent),
    title: 'Add student | ExamGuardian',
  },
  {
    path: 'student/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/student-detail/student-detail').then(m => m.StudentDetailComponent),
    title: 'Student profile | ExamGuardian',
  },
  // Setup
  {
    path: 'exams',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/setup/exams/exams').then(m => m.ExamsComponent),
    title: 'Exam management | ExamGuardian',
  },
  {
    path: 'create-exam',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/setup/exam-builder/exam-builder').then(m => m.ExamBuilderComponent),
    title: 'Create exam | ExamGuardian',
  },
  {
    path: 'edit-exam/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/setup/exam-builder/exam-builder').then(m => m.ExamBuilderComponent),
    title: 'Edit exam | ExamGuardian',
  },

  // Live
  {
    path: 'monitoring',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/live/active-exams-hub/active-exams-hub').then(m => m.ActiveExamsHubComponent),
    title: 'Active exams | ExamGuardian',
  },
  {
    path: 'monitor/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/live/monitor/monitor').then(m => m.MonitorComponent),
    title: 'Live Monitoring | ExamGuardian',
  },

  // Archive
  {
    path: 'reports',
    canDeactivate: [(page: {canLeave(): boolean}) => page.canLeave()],
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/archive/reports-hub/reports-hub').then(m => m.ReportsHubComponent),
    title: 'Reports | ExamGuardian',
  },
  {
    path: 'violation/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/archive/violation-detail/violation-detail').then(m => m.ViolationDetailComponent),
    title: 'Violation details | ExamGuardian',
  },

  { path: '**', redirectTo: 'exams' }
];
